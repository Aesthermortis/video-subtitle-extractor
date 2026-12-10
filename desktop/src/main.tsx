import { useEffect, useRef, useState } from "react";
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
import { SubtitleReview } from "./subtitle-review";
import { useQueue } from "./use-queue";
import "./style.css";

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
  const triggers = useRef<HTMLDivElement>(null);
  const taskDialog = useRef<HTMLDialogElement>(null);
  const queue = useQueue();
  const { selected, active } = queue;
  const configuring = queue.tasks.find((task) => task.id === configuringId);
  const { tag, direction, translate: t } = localeFor(catalogs, settings?.locale ?? "en");
  const taskError = selected?.error;
  const currentError = error ?? (taskError === dismissedError ? undefined : taskError);
  const alert = currentError == null ? null : describeError(currentError, t);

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
            disabled={stopping || (!queue.running && !queue.tasks.some((task) => task.status === "pending"))}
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
              update={(reviewId, change) => selected && queue.updateReview(selected.id, reviewId, change)}
              select={(reviewId) => selected && queue.update(selected.id, { reviewId })} />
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
                  onReset={queue.reset} onRemove={(id) => void queue.remove(id).catch(setError)} onReveal={reveal} />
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
