import { useLayoutEffect, useRef, useState } from "react";
import { ContextMenu, useContextMenu } from "./context-menu";
import type { CueEdits } from "./engine";
import { Icon } from "./icon";
import { describeError } from "./localization";
import type { Translate } from "./localization";
import { canSave, editCue, hasUnsavedChanges, settleDraft, withCueEdit } from "./subtitle-document";
import type { SubtitleDocument } from "./subtitle-document";
import type { Task } from "./use-queue";

type Props = {
  task?: Task;
  t: Translate;
  seek: (ms: number) => void;
  update: (attempt: number, change: (document: SubtitleDocument) => SubtitleDocument) => void;
  save: () => Promise<boolean>;
};

function timestamp(ms: number) {
  const seconds = Math.floor(ms / 1000);
  const whole = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
  return whole.map((unit) => String(unit).padStart(2, "0")).join(":") + "." + String(ms % 1000).padStart(3, "0");
}

export function SubtitleReview({ task, t, ...actions }: Props) {
  const review = task?.document;
  return (
    <section className="review" id="review" aria-labelledby="review-title">
      {task && review ? (
        <ReviewDocument key={review.id} task={task} review={review} t={t} {...actions} />
      ) : (
        <header><h2 id="review-title">{t("subtitles")}</h2></header>
      )}
    </section>
  );
}

function ReviewDocument({ task, review, t, seek, update, save }: Omit<Props, "task"> & { task: Task; review: SubtitleDocument }) {
  const [selected, setSelected] = useState<number>();
  const [editingId, setEditingId] = useState<number>();
  const [menuTarget, setMenuTarget] = useState<{ cueId: number; point?: { x: number; y: number } }>();
  const [error, setError] = useState<unknown>();
  const list = useRef<HTMLDivElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const editStart = useRef("");
  const composing = useRef(false);
  const compositionEnd = useRef<number | undefined>(undefined);
  const restoreFocus = useRef(false);
  const menu = useContextMenu();
  const visible = review.cues.map((cue, cueId) => ({ cue, cueId })).filter(({ cueId }) => review.edits[cueId] !== null);
  const selectedNumber = visible.findIndex(({ cueId }) => cueId === selected) + 1;
  const lastChange = review.history.at(-1);
  const busy = review.saving || task.removing;
  const dirty = hasUnsavedChanges(review);
  const canSeek = !!task.preview && task.status !== "running" && task.status !== "cancelling";
  const described = error == null ? null : describeError(error, t);

  function rowButton(cueId: number | undefined) {
    return list.current?.querySelector<HTMLButtonElement>(`[data-cue-id="${cueId}"] .cue-text`);
  }

  useLayoutEffect(() => {
    if (editingId === undefined) {
      return;
    }
    editor.current?.focus();
    return () => {
      if (composing.current && compositionEnd.current === undefined) {
        composing.current = false;
        update(review.id, (current) => settleDraft({ ...current, composing: false }));
      }
    };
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
    setError(undefined);
    update(review.id, (current) => editCue(current, cueId, value));
  }

  function beginEdit(cueId: number) {
    if (busy || composing.current) {
      return;
    }
    if (cueId === editingId && editor.current) {
      editor.current.focus();
      return;
    }
    editor.current?.blur();
    editStart.current = review.invalidDrafts[cueId] ?? review.edits[cueId] ?? review.cues[cueId].text;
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
    const changed = input.value !== editStart.current;
    const hadInvalidDraft = Object.hasOwn(review.invalidDrafts, cueId);

    if (intent === "cancel") {
      if (changed || hadInvalidDraft) {
        changeCue(cueId, undefined);
      }
    } else if (changed || hadInvalidDraft) {
      if (valid) {
        changeCue(cueId, text);
      } else {
        update(review.id, (current) => ({
          ...current, draft: undefined,
          invalidDrafts: { ...current.invalidDrafts, [cueId]: input.value },
        }));
        if (intent === "confirm") {
          return;
        }
      }
    }

    if (intent !== "blur") {
      restoreFocus.current = true;
      setSelected(cueId);
    }
    editor.current = null;
    setEditingId(undefined);
  }

  function finishComposition(input: HTMLTextAreaElement, cueId: number) {
    const initialText = editStart.current;
    // Let the browser apply the final input before passing the draft to publication.
    compositionEnd.current = window.setTimeout(() => {
      compositionEnd.current = undefined;
      composing.current = false;
      const text = input.value;
      const focused = document.activeElement === input;
      update(review.id, (current) => {
        const next = {
          ...current,
          composing: false,
          draft: text === initialText ? undefined : { cueId, text },
        };
        return focused ? next : settleDraft(next);
      });
      if (!focused && editor.current === input) {
        editor.current = null;
        setEditingId(undefined);
      }
    }, 0);
  }

  function removeCue(cueId: number) {
    if (busy || composing.current) {
      return;
    }
    const position = visible.findIndex((entry) => entry.cueId === cueId);
    restoreFocus.current = true;
    setSelected((visible[position + 1] ?? visible[position - 1])?.cueId);
    changeCue(cueId, null);
  }

  function undo() {
    if (!lastChange || busy || composing.current) {
      return;
    }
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
    if (busy || composing.current) {
      return;
    }
    editor.current?.blur();
    setSelected(cueId);
    setMenuTarget({ cueId, point });
  }

  function saveChanges() {
    if (editor.current) {
      return;
    }
    setError(undefined);
    void save().catch(setError);
  }

  return (
    <>
      <header className="review-header">
        <h2 id="review-title">{t("subtitles")}{dirty && <>
          <span aria-hidden="true">*</span><span className="visually-hidden"> {t("unsavedChanges")}</span>
        </>}</h2>
        <div className="review-actions">
          <button type="button" className="icon-button" aria-label={t("undoCueChange")} title={t("undoCueChange")}
            disabled={!lastChange || busy} onClick={undo}><Icon name="undo" /></button>
          <button type="button" className="icon-button" aria-label={t("saveSubtitles")} title={t("saveSubtitles")}
            onClick={saveChanges} disabled={busy || !canSave(review)}><Icon name="save" /></button>
        </div>
      </header>
      <div className="review-document">
        <div className="cue-list" ref={list} tabIndex={0} role="region" aria-labelledby="review-title"
          onKeyDown={(event) => {
            if (busy || (event.target as Element).closest('textarea, [role="menu"]')) {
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
                      <textarea className="cue-input" ref={editor} rows={1} dir="auto" defaultValue={editStart.current} disabled={busy}
                        aria-label={t("editCue", { number: index + 1 })} aria-invalid={!!errorId || undefined}
                        aria-describedby={errorId}
                        onChange={(event) => {
                          if (composing.current) {
                            return;
                          }
                          const text = event.currentTarget.value;
                          update(review.id, (current) => ({
                            ...current,
                            draft: text === editStart.current ? undefined : { cueId, text },
                          }));
                        }}
                        onBlur={(event) => {
                          if (!composing.current) {
                            finishEdit(event.currentTarget, "blur");
                          }
                        }}
                        onCompositionStart={() => {
                          window.clearTimeout(compositionEnd.current);
                          compositionEnd.current = undefined;
                          composing.current = true;
                          update(review.id, (current) => ({ ...current, composing: true }));
                        }}
                        onCompositionEnd={(event) => finishComposition(event.currentTarget, cueId)}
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
            })}
              {review.state === "live" && review.provisional && (
                <tr className="cue-provisional">
                  <td />
                  <td><bdi className="cue-time">{timestamp(review.provisional.start)}</bdi></td>
                  <td />
                  <td><div className="cue-text" dir="auto">{review.provisional.text}</div></td>
                </tr>
              )}
            </tbody>
          </table>
          {!visible.length && review.history.length > 0 && (
            <p className="panel-empty" role="status">{t("reviewNoCues")}</p>
          )}
          <ContextMenu menu={menu} label={selectedNumber ? t("cueActions", { number: selectedNumber }) : t("subtitles")}
            actions={selected === undefined ? [] : [
            { label: t("editCueText"), icon: "edit", shortcut: { label: "F2", keys: "F2" }, run: () => beginEdit(selected) },
            { label: t("removeCue"), icon: "trash", shortcut: { label: t("deleteShortcut"), keys: "Delete" },
              run: () => removeCue(selected), separated: true, destructive: true },
          ]} />
        </div>
        {described && <p className="review-message review-error" role="alert">{described.title} {described.detail}</p>}
      </div>
    </>
  );
}
