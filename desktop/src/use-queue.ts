import { useLayoutEffect, useRef, useState } from "react";
import { cancelExtraction, extract, openVideos, previewDimensions, previewFrame, removeVideo } from "./engine";
import type { Cue, CueEdits, Options, Preview, Region, Settings, VideoSource } from "./engine";
import { lowerRegion } from "./region";

type Status = "pending" | "running" | "cancelling" | "completed" | "cancelled" | "failed";

export type Review = {
  id: number;
  path: string;
  sourceDigest: string;
  cues: Cue[];
  edits: CueEdits;
  invalidDrafts: Partial<Record<number, string>>;
  history: { cueId: number; previous: CueEdits[number] }[];
};

export type LogEntry = { id: number; video: string; message: string };

export type Task = VideoSource & {
  position: number;
  preview?: Preview;
  region?: Region | null;
  options: Options;
  directory: string | null;
  reviews: Review[];
  reviewId?: number;
  reviewError?: unknown;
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
};

type FrameRequest = { id: number; position: number };

export function useQueue() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selectedId, select] = useState<number>();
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

  function updateReview(id: number, reviewId: number, change: (review: Review) => Review) {
    const task = find(id);
    if (task) {
      update(id, { reviews: task.reviews.map((review) => review.id === reviewId ? change(review) : review) });
    }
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
        status: "pending", progress: 0, reviews: [],
      }));
      replaceTasks([...latest.current, ...added]);
      select((id) => id ?? added[0].id);
    } finally {
      setOpening(false);
    }
  }

  async function remove(id: number) {
    if (batch.current) return;
    await removeVideo(id);
    const remaining = latest.current.filter((task) => task.id !== id);
    replaceTasks(remaining);
    select((current) => current === id ? remaining[0]?.id : current);
  }

  function reset(id: number) {
    if (!batch.current) update(id, { status: "pending", progress: 0, error: undefined });
  }

  async function start() {
    if (batch.current) return;
    const pending = latest.current.filter((task) => task.status === "pending");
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
            const progress = Math.max(0, Math.min(99, Math.floor(
              event.ocr * 0.9 + (event.frames + event.post) * 0.05,
            )));
            update(id, { progress: Math.max(find(id)?.progress ?? 0, progress) });
          });
          if (result.status === "completed") {
            const current = find(id) ?? task;
            const review = current.reviews.find((item) => item.id === current.reviewId);
            const newReview: Review | undefined = result.cues && {
              id: job.attempt, path: result.path, sourceDigest: result.source_digest,
              cues: result.cues, edits: {}, invalidDrafts: {}, history: [],
            };
            const hasChanges = review && (Object.keys(review.edits).length || Object.keys(review.invalidDrafts).length);
            update(id, {
              status: "completed", progress: 100, result: result.path, error: undefined,
              reviewError: result.review_error,
              reviews: newReview ? [...current.reviews, newReview] : current.reviews,
              reviewId: newReview && !hasChanges ? newReview.id : current.reviewId,
            });
          } else {
            update(id, { status: "cancelled" });
          }
        } catch (error) {
          update(id, { status: "failed", error });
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
    if (!job || job.stopped) return;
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

  return { tasks, selected, active, select, update, updateReview, logs, add, remove, reset, start, cancel, running, opening };
}
