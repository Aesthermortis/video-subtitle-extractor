import { getCurrentWindow } from "@tauri-apps/api/window";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { createRoot } from "react-dom/client";
import { ActivityPanel } from "./activity";
import type { ActivityTab } from "./activity";
import { loadLocales, loadSettings, revealFile, saveDefaults, saveLocale, setOutputDirectory } from "./engine";
import type { Settings } from "./engine";
import { Icon } from "./icon";
import { ExtractionOptions } from "./inspector";
import { describeError, localeFor, validCatalogs } from "./localization";
import { VideoPreview } from "./preview";
import { ExtractionQueue } from "./queue";
import { Select } from "./select";
import { Splitter } from "./splitter";
import { canSave, hasUnsavedChanges } from "./subtitle-document";
import { SubtitleReview } from "./subtitle-review";
import { useQueue } from "./use-queue";
import "./style.css";

type TaskAction = { kind: "reset" | "remove"; id: number } | { kind: "close" };
type Confirmation = { action: TaskAction; tasks: number[] };

function App() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [catalogs, setCatalogs] = useState(() => validCatalogs([]));
  const [error, setError] = useState<unknown>(null);
  const [dismissedError, setDismissedError] = useState<unknown>(null);
  const [saving, setSaving] = useState(false);
  const [page, setPage] = useState<"extraction" | "settings">("extraction");
  const [activityTab, setActivityTab] = useState<ActivityTab>("queue");
  const [activityOpen, setActivityOpen] = useState(true);
  const [activitySize, setActivitySize] = useState(29);
  const [reviewSize, setReviewSize] = useState(38);
  const [configuringId, configure] = useState<number>();
  const [confirmation, setConfirmation] = useState<Confirmation>();
  const [saveError, setSaveError] = useState<unknown>();
  const confirming = useRef<HTMLDialogElement>(null);
  const savingConfirmation = useRef(false);
  const triggers = useRef<HTMLDivElement>(null);
  const taskDialog = useRef<HTMLDialogElement>(null);
  const queue = useQueue();
  const { selected, active } = queue;
  const configuring = queue.tasks.find((task) => task.id === configuringId);
  const { tag, direction, translate: t } = localeFor(catalogs, settings?.locale ?? "en");
  const taskError = selected?.error;
  const currentError = error ?? (taskError === dismissedError ? undefined : taskError);
  const alert = currentError == null ? null : describeError(currentError, t);
  const pending = queue.tasks.find((task) => task.id === confirmation?.tasks[0]);
  const pendingDirty = hasUnsavedChanges(pending?.document);
  const confirmationError = saveError == null ? null : describeError(saveError, t);

  async function refreshSettings() {
    setError(null);
    try {
      const [resources, defaults] = await Promise.all([loadLocales(), loadSettings()]);
      setCatalogs(validCatalogs(resources));
      setSettings(defaults);
    } catch (failure) {
      setError(failure);
    }
  }

  useEffect(() => { void refreshSettings(); }, []);
  useEffect(() => {
    document.documentElement.lang = tag;
    document.documentElement.dir = direction;
  }, [tag, direction]);

  useEffect(() => {
    if (configuringId !== undefined && taskDialog.current && !taskDialog.current.open) {
      taskDialog.current.showModal();
    }
  }, [configuringId]);

  useEffect(() => {
    const dialog = confirming.current;
    if (pending && !pendingDirty && !savingConfirmation.current) {
      dialog?.close();
      setConfirmation(undefined);
      return;
    }
    if (pending && dialog && !dialog.open) {
      dialog.showModal();
    }
  }, [pending?.id, pendingDirty]);

  async function perform(action: TaskAction) {
    if (action.kind === "close") {
      await getCurrentWindow().destroy();
    } else if (action.kind === "reset") {
      queue.reset(action.id);
    } else {
      await queue.remove(action.id);
    }
  }

  function request(action: TaskAction) {
    const id = action.kind === "close" ? undefined : action.id;
    if (confirmation || queue.isSaving(id)) return;
    const tasks = queue.pendingDocuments(id);
    if (tasks.length) {
      setSaveError(undefined);
      setConfirmation({ action, tasks });
    } else {
      void perform(action).catch(setError);
    }
  }

  const requestClose = useEffectEvent(() => request({ kind: "close" }));
  useEffect(() => {
    let active = true;
    const listening = getCurrentWindow().onCloseRequested((event) => {
      event.preventDefault();
      requestClose();
    });
    void listening.catch((failure) => {
      if (active) setError(failure);
    });
    return () => {
      active = false;
      void listening.then((unlisten) => unlisten(), () => {});
    };
  }, []);

  async function resolveConfirmation(save: boolean) {
    if (!confirming.current?.open || !confirmation || !pending || queue.isSaving(pending.id)) return;
    setSaveError(undefined);
    if (save) {
      savingConfirmation.current = true;
      try {
        if (!await queue.saveDocument(pending.id)) return;
      } catch (failure) {
        setSaveError(failure);
        return;
      } finally {
        savingConfirmation.current = false;
      }
    }
    const remaining = confirmation.tasks.slice(1);
    if (remaining.length) {
      setConfirmation({ action: confirmation.action, tasks: remaining });
      confirming.current?.querySelector<HTMLButtonElement>("[data-cancel]")?.focus();
    } else {
      confirming.current?.close();
      void perform(confirmation.action).catch(setError);
    }
  }

  async function changePreferences(persist: () => Promise<Settings | null>, optimistic?: Settings) {
    setError(null);
    setSaving(true);
    if (optimistic) setSettings(optimistic);
    try {
      const saved = await persist();
      if (saved) setSettings(saved);
    } catch (failure) {
      if (optimistic) setSettings(settings);
      setError(failure);
    } finally {
      setSaving(false);
    }
  }

  function addVideos() {
    if (!settings) return;
    setError(null);
    void queue.add(settings, t("videoFiles")).catch(setError);
  }

  function reveal(id: number, subtitle: boolean) {
    void revealFile(id, subtitle).catch(setError);
  }

  const video = selected?.preview?.video;
  const frameRate = video && new Intl.NumberFormat(tag, { maximumFractionDigits: 2 }).format(video.fps);
  const isEditingDisabled = !selected || active?.id === selected.id;
  const percent = new Intl.NumberFormat(tag, { style: "percent" });
  const stopping = active?.status === "cancelling";
  const runLabel = t(stopping ? "cancelling" : queue.running ? "stopQueue" : "runQueue");

  function seek(position: number) {
    if (selected) queue.update(selected.id, { position, error: undefined });
  }

  function toggleActivity(tab: ActivityTab) {
    if (activityOpen && activityTab === tab) {
      setActivityOpen(false);
    } else {
      setActivityTab(tab);
      setActivityOpen(true);
    }
  }

  return (
    <div className="application">
      <nav className="navigation" aria-label={t("navigation")}>
        <button type="button" className="icon-button" aria-label={t("extraction")} title={t("extraction")}
          aria-current={page === "extraction" ? "page" : undefined} onClick={() => setPage("extraction")}>
          <Icon name="extraction" />
        </button>
        <button type="button" className="icon-button" aria-label={t("settings")} title={t("settings")}
          aria-current={page === "settings" ? "page" : undefined} onClick={() => setPage("settings")}>
          <Icon name="settings" />
        </button>
      </nav>
      <main className="extraction-page" hidden={page !== "extraction"}>
        <header className="app-bar">
          <button type="button" className="open-button" disabled={queue.opening || !settings || saving}
            onClick={addVideos}>
            <Icon name="folder" />{t(queue.opening ? "openingVideo" : "addVideos")}
          </button>
          <button type="button" className="icon-button queue-control" aria-label={runLabel} title={runLabel}
            disabled={stopping || !!active?.document?.saving
              || (!queue.running && !queue.tasks.some((task) => task.status === "pending" && !task.removing))}
            onClick={() => queue.running ? void queue.cancel().catch(setError) : void queue.start()}>
            <Icon name={queue.running ? "stop" : "play"} />
          </button>
          <div className="source">
            {video && <span className="video-format">{video.width} × {video.height} · {frameRate} FPS{video.codec ? ` · ${video.codec.toUpperCase()}` : ""}</span>}
          </div>
        </header>
        <div className={`workspace${activityOpen ? " with-activity" : ""}`}
          style={{ "--activity-size": `${activitySize}%`, "--review-size": `${reviewSize}%` } as CSSProperties}>
          <div className="workspace-center">
            <div className={`workbench${video ? " with-preview" : ""}`}>
              <section aria-label={t("previewFrame")} className="preview-panel"
                style={video ? { "--video-aspect": video.width / video.height } as CSSProperties : undefined}>
                {selected?.preview ? (
                  <VideoPreview key={selected.id} preview={selected.preview} position={selected.position}
                    region={selected.region ?? null} disabled={isEditingDisabled}
                    seeking={selected.position !== selected.preview.frame} t={t}
                    onSeek={seek}
                    onRegion={(region) => queue.update(selected.id, { region })} />
                ) : (
                  <div className="viewer empty-viewer">
                    <span className="empty-frame" aria-hidden="true"><i /></span>
                    <p>{t(selected ? selected.error ? "previewFailed" : "loadingPreview" : "noVideo")}</p>
                  </div>
                )}
              </section>
            </div>
            <Splitter axis="vertical" label={t("resizeReview")} controls="review" value={reviewSize}
              min={32} max={60} onChange={setReviewSize} />
            <SubtitleReview task={selected} t={t}
              seek={(ms) => video && seek(Math.min(video.frame_count - 1, Math.max(0, Math.round(ms * video.fps / 1000))))}
              update={(attempt, change) => selected && queue.updateDocument(selected.id, attempt, change)}
              save={() => selected ? queue.saveDocument(selected.id) : Promise.resolve(false)} />
          </div>
          {activityOpen && (
            <>
              <Splitter axis="horizontal" label={t("resizeActivity")} controls="activity" value={activitySize}
                min={24} max={55} onChange={setActivitySize} />
              <ActivityPanel tab={activityTab} choose={setActivityTab} logs={queue.logs} t={t}
                close={() => {
                  setActivityOpen(false);
                  triggers.current?.querySelector<HTMLButtonElement>(`[data-panel="${activityTab}"]`)?.focus();
                }}>
                <ExtractionQueue tasks={queue.tasks} selectedId={selected?.id} percent={percent}
                  running={queue.running} t={t} onSelect={queue.select} onConfigure={configure}
                  onReset={(id) => request({ kind: "reset", id })}
                  onRemove={(id) => request({ kind: "remove", id })} onReveal={reveal} />
              </ActivityPanel>
            </>
          )}
        </div>
        <footer className="activity-bar">
          <div ref={triggers}>
            {(["queue", "logs"] as const).map((tab) => <button key={tab} type="button" data-panel={tab}
              aria-expanded={activityOpen && activityTab === tab} aria-controls={activityOpen ? "activity" : undefined}
              onClick={() => toggleActivity(tab)}><Icon name={tab} />{t(tab)}</button>)}
          </div>
        </footer>
        <dialog ref={taskDialog} className="task-dialog" aria-labelledby="task-options-title"
          onClose={() => configure(undefined)}>
          {settings && configuring && <>
            <header>
              <div><h2 id="task-options-title">{t("taskOptions")}</h2><p dir="auto">{configuring.name}</p></div>
              <button type="button" className="icon-button plain" aria-label={t("close")} title={t("close")}
                onClick={() => taskDialog.current?.close()}><Icon name="close" /></button>
            </header>
            <ExtractionOptions settings={settings} options={configuring.options} hasRegion={configuring.region != null}
              disabled={active?.id === configuring.id} t={t}
              onChange={(key, value) => queue.update(configuring.id, {
                options: { ...configuring.options, [key]: value },
              })} />
          </>}
        </dialog>
      </main>
      <main className="settings-page" hidden={page !== "settings"}>
        <h1>{t("settings")}</h1>
        {settings ? (
          <div className="settings-content" aria-busy={saving}>
            <section aria-labelledby="general-title">
              <h2 id="general-title">{t("general")}</h2>
              <div className="setting-row">
                <label htmlFor="interface-language">{t("interfaceLanguage")}</label>
                <Select id="interface-language" value={tag} disabled={saving}
                  onChange={(event) => {
                    const locale = event.currentTarget.value;
                    void changePreferences(async () => ({ ...settings, locale: await saveLocale(locale) }));
                  }}>
                  {catalogs.map(({ locale, name }) => (
                    <option key={locale} value={locale} lang={locale}>{name}</option>
                  ))}
                </Select>
              </div>
            </section>
            <section aria-labelledby="defaults-title">
              <h2 id="defaults-title">{t("extractionDefaults")}</h2>
              <p className="section-description">{t("defaultsForNewTasks")}</p>
              <ExtractionOptions settings={settings} options={settings.options} disabled={saving} t={t}
                outputDirectory={
                  <div className="setting-row">
                    <div>
                      <p className="setting-label" id="output-directory-label">{t("outputDirectory")}</p>
                      <p className="field-help" id="current-output-directory"
                        title={settings.output_directory ?? undefined}>
                        <bdi>{settings.output_directory ?? t("nextToSource")}</bdi>
                      </p>
                    </div>
                    <div className="folder-actions">
                      <button type="button" aria-describedby="output-directory-label current-output-directory"
                        onClick={() => void changePreferences(() => setOutputDirectory(true))}>
                        {t("chooseFolder")}
                      </button>
                      {settings.output_directory && (
                        <button type="button" onClick={() => void changePreferences(() => setOutputDirectory(false))}>
                          {t("resetFolder")}
                        </button>
                      )}
                    </div>
                  </div>
                }
                onChange={(key, value) => void changePreferences(() => saveDefaults({ [key]: value }), {
                  ...settings, options: { ...settings.options, [key]: value },
                })} />
            </section>
          </div>
        ) : alert ? <button type="button" onClick={() => void refreshSettings()}>{t("retry")}</button>
          : <p className="loading" role="status">{t("loading")}</p>}
      </main>

      <dialog ref={confirming} className="unsaved-dialog" aria-labelledby="unsaved-title"
        aria-describedby="unsaved-video unsaved-prompt" onClose={() => setConfirmation(undefined)}
        onCancel={(event) => { if (pending?.document?.saving) event.preventDefault(); }}>
        {pending && <>
          <h1 id="unsaved-title">{t("unsavedChanges")}</h1>
          <p id="unsaved-video"><bdi>{pending.name}</bdi></p>
          <p id="unsaved-prompt">{t(canSave(pending.document) || pending.document?.saving ? "saveChangesPrompt" : "discardChangesPrompt")}</p>
          {confirmationError && <p className="review-error" role="alert">{confirmationError.title} {confirmationError.detail}</p>}
          <form method="dialog">
            <button type="submit" data-cancel autoFocus disabled={pending.document?.saving}>{t("cancel")}</button>
            <button type="button" disabled={pending.document?.saving} onClick={() => void resolveConfirmation(false)}>
              {t("discardChanges")}
            </button>
            {(canSave(pending.document) || pending.document?.saving) && (
              <button type="button" disabled={pending.document?.saving} onClick={() => void resolveConfirmation(true)}>
                {t("saveChanges")}
              </button>
            )}
          </form>
        </>}
      </dialog>

      {alert && (
        <aside className="notice">
          <div role="alert"><strong>{alert.title}</strong>{alert.detail && <p>{alert.detail}</p>}</div>
          <button type="button" onClick={() => {
            setError(null);
            setDismissedError(taskError);
          }}>{t("dismiss")}</button>
        </aside>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
