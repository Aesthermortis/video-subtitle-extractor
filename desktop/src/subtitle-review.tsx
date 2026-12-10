import { useLayoutEffect, useRef, useState } from "react";
import { ContextMenu, useContextMenu } from "./context-menu";
import { exportReview } from "./engine";
import type { CueEdits } from "./engine";
import { Icon } from "./icon";
import { describeError } from "./localization";
import type { Translate } from "./localization";
import { Select } from "./select";
import type { Review, Task } from "./use-queue";

type Props = {
  task?: Task;
  t: Translate;
  seek: (ms: number) => void;
  update: (reviewId: number, change: (review: Review) => Review) => void;
  select: (reviewId: number) => void;
};

function timestamp(ms: number) {
  const seconds = Math.floor(ms / 1000);
  const whole = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
  return whole.map((unit) => String(unit).padStart(2, "0")).join(":") + "." + String(ms % 1000).padStart(3, "0");
}

function withCueEdit(edits: CueEdits, cueId: number, value: CueEdits[number]) {
  const next = { ...edits };
  if (value === undefined) {
    delete next[cueId];
  } else {
    next[cueId] = value;
  }
  return next;
}

export function SubtitleReview({ task, t, ...actions }: Props) {
  const review = task?.reviews.find((item) => item.id === task.reviewId);
  return (
    <section className="review" id="review" aria-labelledby="review-title">
      {task && review ? (
        <ReviewDocument key={review.id} task={task} review={review} t={t} {...actions} />
      ) : (
        <>
          <header><h2 id="review-title">{t("subtitles")}</h2></header>
          <p className="review-placeholder" role="status">{t(task?.reviewError ? "reviewFailed" : "reviewEmpty")}</p>
        </>
      )}
    </section>
  );
}

function ReviewDocument({ task, review, t, seek, update, select }: Omit<Props, "task"> & { task: Task; review: Review }) {
  const [selected, setSelected] = useState<number>();
  const [editingId, setEditingId] = useState<number>();
  const [menuTarget, setMenuTarget] = useState<{ cueId: number; point?: { x: number; y: number } }>();
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<string>();
  const [error, setError] = useState<unknown>();
  const list = useRef<HTMLDivElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const composing = useRef(false);
  const restoreFocus = useRef(false);
  const menu = useContextMenu();
  const visible = review.cues.map((cue, cueId) => ({ cue, cueId })).filter(({ cueId }) => review.edits[cueId] !== null);
  const selectedNumber = visible.findIndex(({ cueId }) => cueId === selected) + 1;
  const lastChange = review.history.at(-1);
  const hasInvalidDraft = visible.some(({ cueId }) => Object.hasOwn(review.invalidDrafts, cueId));
  const canSeek = !!task.preview && task.status !== "running" && task.status !== "cancelling";
  const described = error == null ? null : describeError(error, t);

  function rowButton(cueId: number | undefined) {
    return list.current?.querySelector<HTMLButtonElement>(`[data-cue-id="${cueId}"] .cue-text`);
  }

  useLayoutEffect(() => {
    if (editingId !== undefined) {
      editor.current?.focus();
    }
  }, [editingId]);

  useLayoutEffect(() => {
    if (restoreFocus.current) {
      restoreFocus.current = false;
      (rowButton(selected) ?? list.current)?.focus();
    }
    if (menuTarget) {
      const button = rowButton(menuTarget.cueId);
      if (button) {
        menu.button.current = button;
        menu.open(menuTarget.point);
        setMenuTarget(undefined);
      }
    }
  });

  function changeCue(cueId: number, value: string | null | undefined) {
    setSaved(undefined);
    setError(undefined);
    update(review.id, (current) => {
      const invalidDrafts = { ...current.invalidDrafts };
      if (value !== null) {
        delete invalidDrafts[cueId];
      }
      if (value === undefined) {
        return { ...current, invalidDrafts };
      }
      const previous = current.edits[cueId];
      const next = value === current.cues[cueId].text ? undefined : value;
      if (previous === next) {
        return { ...current, invalidDrafts };
      }
      return {
        ...current,
        invalidDrafts,
        edits: withCueEdit(current.edits, cueId, next),
        history: [...current.history, { cueId, previous }],
      };
    });
  }

  function beginEdit(cueId: number) {
    if (saving) {
      return;
    }
    if (cueId === editingId && editor.current) {
      editor.current.focus();
      return;
    }
    editor.current?.blur();
    setSelected(cueId);
    setEditingId(cueId);
  }

  function finishEdit(input: HTMLTextAreaElement, intent: "blur" | "confirm" | "cancel") {
    if (editor.current !== input || editingId === undefined) {
      return;
    }
    const cueId = editingId;
    const committed = review.edits[cueId] ?? review.cues[cueId].text;
    const text = input.value === committed ? committed : input.value.trimEnd();
    const valid = text === committed || (!!text && text.split("\n").every((line) => !!line.trim()));
    const hadInvalidDraft = Object.hasOwn(review.invalidDrafts, cueId);

    if (intent === "cancel") {
      if (hadInvalidDraft) {
        changeCue(cueId, undefined);
      }
    } else if (valid) {
      if (text !== committed || hadInvalidDraft) {
        changeCue(cueId, text);
      }
    } else {
      update(review.id, (current) => ({
        ...current,
        invalidDrafts: { ...current.invalidDrafts, [cueId]: input.value },
      }));
      if (intent === "confirm") {
        return;
      }
    }

    if (intent !== "blur") {
      restoreFocus.current = true;
      setSelected(cueId);
    }
    editor.current = null;
    setEditingId(undefined);
  }

  function removeCue(cueId: number) {
    if (saving) {
      return;
    }
    const position = visible.findIndex((entry) => entry.cueId === cueId);
    restoreFocus.current = true;
    setSelected((visible[position + 1] ?? visible[position - 1])?.cueId);
    changeCue(cueId, null);
  }

  function undo() {
    if (!lastChange || saving) {
      return;
    }
    setSaved(undefined);
    setError(undefined);
    setSelected(lastChange.cueId);
    restoreFocus.current = true;
    update(review.id, (current) => ({
      ...current,
      edits: withCueEdit(current.edits, lastChange.cueId, lastChange.previous),
      history: current.history.slice(0, -1),
    }));
  }

  function openCueMenu(cueId: number, point?: { x: number; y: number }) {
    if (saving) {
      return;
    }
    editor.current?.blur();
    setSelected(cueId);
    setMenuTarget({ cueId, point });
  }

  async function save() {
    if (editor.current || hasInvalidDraft) {
      return;
    }
    setSaving(true);
    setSaved(undefined);
    setError(undefined);
    try {
      const result = await exportReview(task.id, review.path, review.sourceDigest, review.edits, t("subtitleFiles"));
      setSaved(result ?? undefined);
    } catch (failure) {
      setError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <header className="review-header">
        <h2 id="review-title">{t("subtitles")}</h2>
        {task.reviews.length > 1 && <Select className="review-version" aria-label={t("subtitleVersion")}
          value={review.id} disabled={saving} onChange={(event) => select(Number(event.currentTarget.value))}>
          {task.reviews.map((version) => <option key={version.id} value={version.id}>
            {version.path.split(/[\\/]/).pop()}
          </option>)}
        </Select>}
        <div className="review-actions">
          <button type="button" className="icon-button" aria-label={t("undoCueChange")} title={t("undoCueChange")}
            disabled={!lastChange || saving} onClick={undo}><Icon name="undo" /></button>
          <button type="button" className="icon-button" aria-label={t("saveReviewed")} title={t("saveReviewed")}
            onClick={() => void save()} disabled={saving || hasInvalidDraft || !visible.length}><Icon name="save" /></button>
        </div>
      </header>
      <div className="review-document">
        <div className="cue-list" ref={list} tabIndex={0} role="region" aria-labelledby="review-title"
          onKeyDown={(event) => {
            if (saving || (event.target as Element).closest('textarea, [role="menu"]')) {
              return;
            }
            if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === "z" && lastChange) {
              event.preventDefault();
              undo();
              return;
            }
            if (selected === undefined) {
              return;
            }
            if (event.key === "F2") {
              event.preventDefault();
              beginEdit(selected);
            } else if (event.key === "Delete") {
              event.preventDefault();
              removeCue(selected);
            } else if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
              event.preventDefault();
              openCueMenu(selected);
            }
          }}>
          <table>
            <colgroup><col className="cue-number-column" /><col className="cue-time-column" />
              <col className="cue-time-column" /><col /></colgroup>
            <thead><tr>
              <th scope="col">#</th>
              <th scope="col">{t("cueStart")}</th>
              <th scope="col">{t("cueEnd")}</th>
              <th scope="col">{t("cueText")}</th>
            </tr></thead>
            <tbody>{visible.map(({ cue, cueId }, index) => {
              const invalidDraft = review.invalidDrafts[cueId];
              const text = invalidDraft ?? review.edits[cueId] ?? cue.text;
              const errorId = invalidDraft !== undefined ? `cue-input-error-${cueId}` : undefined;
              return (
                <tr key={cueId} data-cue-id={cueId} className={cueId === selected ? "selected" : undefined}
                  onFocus={() => setSelected(cueId)}
                  onClick={(event) => {
                    setSelected(cueId);
                    if (!(event.target as Element).closest("button, textarea")) {
                      rowButton(cueId)?.focus();
                    }
                  }}
                  onDoubleClick={(event) => {
                    if (canSeek && !(event.target as Element).closest("textarea")) {
                      seek(cue.start);
                    }
                  }}
                  onContextMenu={(event) => {
                    event.preventDefault();
                    openCueMenu(cueId, { x: event.clientX, y: event.clientY });
                  }}>
                  <td className="row-number">{index + 1}</td>
                  <td><bdi className="cue-time">{timestamp(cue.start)}</bdi></td>
                  <td><bdi className="cue-time">{timestamp(cue.end)}</bdi></td>
                  <td>
                    {editingId === cueId ? (
                      <textarea className="cue-input" ref={editor} rows={1} dir="auto" defaultValue={text}
                        aria-label={t("editCue", { number: index + 1 })} aria-invalid={!!errorId || undefined}
                        aria-describedby={errorId}
                        onBlur={(event) => {
                          if (!composing.current) {
                            finishEdit(event.currentTarget, "blur");
                          }
                        }}
                        onCompositionStart={() => { composing.current = true; }}
                        onCompositionEnd={(event) => {
                          composing.current = false;
                          if (document.activeElement !== event.currentTarget) {
                            finishEdit(event.currentTarget, "blur");
                          }
                        }}
                        onKeyDown={(event) => {
                          if (composing.current || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) {
                            return;
                          }
                          if (event.key === "Escape" || (event.key === "Enter" && !event.shiftKey)) {
                            event.preventDefault();
                            finishEdit(event.currentTarget, event.key === "Enter" ? "confirm" : "cancel");
                          }
                        }} />
                    ) : (
                      <button type="button" className="cue-text plain" aria-pressed={selected === cueId}
                        aria-keyshortcuts={canSeek ? "Enter F2 Delete Shift+F10" : "F2 Delete Shift+F10"}
                        aria-describedby={errorId}
                        data-edited={Object.hasOwn(review.edits, cueId) || undefined} dir="auto"
                        onClick={(event) => { if (event.detail === 0 && canSeek) { seek(cue.start); } }}>
                        {text || <span className="visually-hidden">{t("cueActions", { number: index + 1 })}</span>}
                      </button>
                    )}
                    {errorId && <p className="review-error" id={errorId} role="alert">{t("invalidCueText")}</p>}
                  </td>
                </tr>
              );
            })}</tbody>
          </table>
          {!visible.length && <p className="panel-empty" role="status">{t("reviewNoCues")}</p>}
          <ContextMenu menu={menu} label={selectedNumber ? t("cueActions", { number: selectedNumber }) : t("subtitles")}
            actions={selected === undefined ? [] : [
            { label: t("editCueText"), icon: "edit", shortcut: { label: "F2", keys: "F2" }, run: () => beginEdit(selected) },
            { label: t("removeCue"), icon: "trash", shortcut: { label: t("deleteShortcut"), keys: "Delete" },
              run: () => removeCue(selected), separated: true, destructive: true },
          ]} />
        </div>
        {described && <p className="review-message review-error" role="alert">{described.title} {described.detail}</p>}
        {saved && <p className="review-message" role="status" title={saved}>{t("exportedReview")}</p>}
      </div>
    </>
  );
}
