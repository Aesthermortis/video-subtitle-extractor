import { useLayoutEffect, useRef, useState } from "react";
import { cancelExtraction, extract, openVideos, previewDimensions, previewFrame, publishExtraction, removeVideo, saveReview } from "./engine";
import type { Cue, CueEdits, Options, Preview, Region, Settings, SubtitleEvent, VideoSource } from "./engine";
import { lowerRegion } from "./region";
import { canSave, editedCues, hasUnsavedChanges, interrupt, settleDraft } from "./subtitle-document";
import type { SubtitleDocument } from "./subtitle-document";

type Status = "pending" | "running" | "cancelling" | "completed" | "cancelled" | "failed";

function emptyDocument(id: number) {
  return { id, edits: {}, savedEdits: {}, invalidDrafts: {}, history: [] };
}

export type LogEntry = { id: number; video: string; message: string };

export type Task = VideoSource & {
  position: number;
  preview?: Preview;
  region?: Region | null;
  options: Options;
  directory: string | null;
  document?: SubtitleDocument;
  removing?: boolean;
  status: Status;
  progress: number;
  result?: string;
  error?: unknown;
};

type Run = {
  id: number;
  attempt: number;
  started: boolean;
  stopped: boolean;
  prepared?: Cue[];
  finalEdits?: CueEdits;
  publicationError?: unknown;
};

type FrameRequest = { id: number; position: number };

export function useQueue() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selectedId, setSelectedId] = useState<number>();
  const [activeId, setActiveId] = useState<number>();
  const [running, setRunning] = useState(false);
  const [opening, setOpening] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const nextLog = useRef(0);
  const latest = useRef<Task[]>([]);
  const requestedFrame = useRef<FrameRequest | null>(null);
  const readingFrame = useRef(false);
  const run = useRef<Run | null>(null);
  const batch = useRef(false);
  const nextAttempt = useRef(Date.now());

  const selected = tasks.find((task) => task.id === selectedId);
  const active = tasks.find((task) => task.id === activeId);

  function replaceTasks(next: Task[]) {
    latest.current = next;
    setTasks(next);
  }

  function update(id: number, patch: Partial<Task>) {
    replaceTasks(latest.current.map((task) => task.id === id ? { ...task, ...patch } : task));
  }

  function find(id: number) {
    return latest.current.find((task) => task.id === id);
  }

  function updateDocument(id: number, attempt: number, change: (document: SubtitleDocument) => SubtitleDocument) {
    const task = find(id);
    if (task?.document?.id === attempt && !task.removing) {
      const document = change(task.document);
      update(id, { document });
      const job = run.current;
      if (job?.id === id && job.prepared && !document.composing) {
        preparePublication(job, job.prepared);
      }
    }
  }

  function select(id: number) {
    const current = selectedId === undefined ? undefined : find(selectedId);
    if (current?.document?.draft) {
      updateDocument(current.id, current.document.id, settleDraft);
    }
    setSelectedId(id);
  }

  function pendingDocuments(id?: number) {
    const tasks = latest.current.filter((task) => id === undefined || task.id === id);
    for (const task of tasks) {
      if (task.document?.draft) updateDocument(task.id, task.document.id, settleDraft);
    }
    return tasks.map((task) => task.id).filter((taskId) => hasUnsavedChanges(find(taskId)?.document));
  }

  function isSaving(id?: number) {
    return latest.current.some((task) => (id === undefined || task.id === id) && task.document?.saving);
  }

  async function saveDocument(id: number) {
    const task = find(id);
    if (!task || task.removing) return false;
    const current = task.document;
    if (current?.draft) updateDocument(id, current.id, settleDraft);
    const document = find(id)?.document;
    if (document?.state !== "published" || !canSave(document)) return false;
    updateDocument(id, document.id, (current) => ({ ...current, saving: true }));
    try {
      const digest = await saveReview(id, document.sourceDigest, editedCues(document));
      updateDocument(id, document.id, (current) => current.state === "published" ? {
        ...current, sourceDigest: digest, savedEdits: document.edits,
      } : current);
      return true;
    } finally {
      updateDocument(id, document.id, (current) => ({ ...current, saving: false }));
    }
  }

  function showSubtitles(job: Run, event: SubtitleEvent) {
    const task = find(job.id);
    if (!task) return;
    const live = task.document;
    if (live?.id === job.attempt && live.state === "live") {
      update(job.id, { document: {
        ...live,
        cues: event.closed.length ? [...live.cues, ...event.closed] : live.cues,
        provisional: event.provisional,
      } });
    } else if (!live && (event.closed.length || event.provisional)) {
      update(job.id, { document: {
        ...emptyDocument(job.attempt), state: "live", cues: event.closed, provisional: event.provisional,
      } });
    }
  }

  function endLiveDocument(job: Run) {
    const document = find(job.id)?.document;
    if (document) updateDocument(job.id, document.id, interrupt);
  }

  function preparePublication(job: Run, cues: Cue[]) {
    if (job.stopped || job.finalEdits) return;
    const live = find(job.id)?.document;
    if (live?.composing) {
      job.prepared = cues;
      return;
    }
    job.prepared = undefined;
    const matches = live && live.cues.every((cue, index) =>
      cue.start === cues[index]?.start && cue.end === cues[index].end);

    function abort(error: unknown) {
      job.publicationError = error;
      void cancelExtraction(job.id, job.attempt).catch(() => {});
    }

    if (live && !matches && (hasUnsavedChanges(live) || live.history.length)) {
      abort({ code: "reviewFailed" });
      return;
    }
    const document = settleDraft({
      ...(matches ? live : emptyDocument(live ? ++nextAttempt.current : job.attempt)),
      state: "live", provisional: null, cues, saving: true,
    });
    job.finalEdits = document.edits;
    update(job.id, { document });
    void publishExtraction(job.id, job.attempt, editedCues(document)).catch(abort);
  }

  const position = selected?.position;
  const initialPreviewFailed = !selected?.preview && selected?.error !== undefined;

  async function readLatestFrame() {
    if (readingFrame.current) return;
    readingFrame.current = true;
    try {
      while (requestedFrame.current) {
        const request = requestedFrame.current;
        const { id, position } = request;
        try {
          const preview = await previewFrame(id, position);
          const task = find(id);
          if (requestedFrame.current === request && task) {
            update(id, {
              preview,
              region: task.region === undefined ? lowerRegion(preview.video) : task.region,
            });
          }
        } catch (error) {
          const task = find(id);
          if (requestedFrame.current === request && task) {
            update(id, {
              ...(task.preview ? { position: task.preview.frame } : {}),
              status: !task.preview && task.status === "pending" ? "failed" : task.status,
              error,
            });
          }
        } finally {
          if (requestedFrame.current === request) requestedFrame.current = null;
        }
      }
    } finally {
      readingFrame.current = false;
    }
  }

  useLayoutEffect(() => {
    if (selectedId === undefined || position === undefined || initialPreviewFailed) return;
    const request = { id: selectedId, position };
    requestedFrame.current = request;
    void readLatestFrame();
    return () => {
      if (requestedFrame.current === request) requestedFrame.current = null;
    };
  }, [selectedId, position, initialPreviewFailed]);

  async function add(settings: Settings, label: string) {
    setOpening(true);
    try {
      const sources = await openVideos(label);
      if (!sources.length) return;
      const added: Task[] = sources.map((source) => ({
        ...source, position: 0, options: { ...settings.options }, directory: settings.output_directory,
        status: "pending", progress: 0,
      }));
      replaceTasks([...latest.current, ...added]);
      setSelectedId((id) => id ?? added[0].id);
    } finally {
      setOpening(false);
    }
  }

  async function remove(id: number) {
    const task = find(id);
    if (!task || batch.current || task.removing || task.document?.saving) return;
    update(id, { removing: true });
    try {
      await removeVideo(id);
    } catch (error) {
      update(id, { removing: false });
      throw error;
    }
    const remaining = latest.current.filter((task) => task.id !== id);
    replaceTasks(remaining);
    setSelectedId((current) => current === id ? remaining[0]?.id : current);
  }

  function reset(id: number) {
    if (!batch.current && !find(id)?.removing) {
      update(id, { status: "pending", progress: 0, document: undefined, error: undefined });
    }
  }

  async function start() {
    if (batch.current) return;
    const pending = latest.current.filter((task) => task.status === "pending" && !task.removing);
    if (!pending.length) return;
    batch.current = true;
    setRunning(true);
    try {
      for (const { id } of pending) {
        const job: Run = { id, attempt: ++nextAttempt.current, started: false, stopped: false };
        run.current = job;
        setActiveId(id);
        update(id, { status: "running", progress: 0, error: undefined });
        try {
          if (find(id)?.region === undefined) {
            const dimensions = await previewDimensions(id);
            if (find(id)?.region === undefined) update(id, { region: lowerRegion(dimensions) });
          }
          const task = find(id);
          if (job.stopped || !task) {
            update(id, { status: "cancelled" });
            break;
          }
          job.started = true;
          const result = await extract(id, job.attempt, task.options, task.region ?? null, task.directory, (event) => {
            if (run.current !== job) return;
            if (event.type === "log") {
              const entry = { id: ++nextLog.current, video: task.name, message: event.message };
              setLogs((current) => [...current.slice(-499), entry]);
              return;
            }
            if (event.type === "subtitles") {
              showSubtitles(job, event);
              return;
            }
            if (event.type === "prepared") {
              preparePublication(job, event.cues);
              return;
            }
            const progress = Math.max(0, Math.min(99, Math.floor(
              event.ocr * 0.9 + (event.frames + event.post) * 0.05,
            )));
            update(id, { progress: Math.max(find(id)?.progress ?? 0, progress) });
          });
          run.current = null;
          if (job.publicationError) throw job.publicationError;
          if (result.status === "completed") {
            const current = find(id)?.document;
            if (current?.state !== "live" || !job.finalEdits) throw { code: "reviewFailed" };
            const { provisional: _provisional, ...retained } = current;
            const document: SubtitleDocument = {
              ...retained, state: "published",
              sourceDigest: result.source_digest, savedEdits: job.finalEdits, saving: false,
            };
            update(id, {
              status: "completed", progress: 100, result: result.path, error: undefined,
              document,
            });
          } else {
            endLiveDocument(job);
            update(id, { status: "cancelled" });
          }
        } catch (error) {
          run.current = null;
          endLiveDocument(job);
          update(id, { status: "failed", error: job.publicationError ?? error });
        }
        if (job.stopped) break;
      }
    } finally {
      run.current = null;
      setActiveId(undefined);
      setRunning(false);
      batch.current = false;
    }
  }

  async function cancel() {
    const job = run.current;
    if (!job || job.stopped || job.finalEdits) return;
    job.stopped = true;
    update(job.id, { status: "cancelling" });
    try {
      if (job.started) await cancelExtraction(job.id, job.attempt);
    } catch (error) {
      if (run.current === job) update(job.id, { status: "running" });
      job.stopped = false;
      throw error;
    }
  }

  return { tasks, selected, active, select, update, updateDocument, pendingDocuments, isSaving, saveDocument,
    logs, add, remove, reset, start, cancel, running, opening };
}
