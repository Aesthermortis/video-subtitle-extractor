import { Channel, invoke } from "@tauri-apps/api/core";

export type Mode = "auto" | "fast" | "accurate";
export type Region = [left: number, top: number, right: number, bottom: number];

export type Options = {
  language: string;
  mode: Mode;
  hardware_acceleration: boolean;
  video_sub_finder_decoder: string;
  generate_txt: boolean;
  subtitle_area: number;
  extract_frequency: number;
  drop_score: number;
  threshold_text_similarity: number;
  subtitle_area_deviation_rate: number;
  video_sub_finder_cpu_cores: number;
  word_segmentation: boolean;
  delete_empty_timestamp: boolean;
};

export type RangedOption = Exclude<{
  [Key in keyof Options]: Options[Key] extends number ? Key : never
}[keyof Options], "subtitle_area">;

export type Settings = {
  locale: string;
  output_directory: string | null;
  options: Options;
  languages: string[];
  modes: Mode[];
  decoders: string[];
  ranges: Record<RangedOption, [minimum: number, maximum: number]>;
};

export type VideoSource = { id: number; name: string };

export type Preview = {
  frame: number;
  image: string;
  video: {
    name: string;
    width: number;
    height: number;
    fps: number;
    frame_count: number;
    codec: string;
  };
};

export type Progress = {
  type: "progress";
  ocr: number;
  frames: number;
  post: number;
};

export type Cue = { start: number; end: number; text: string };
export type CueEdits = Partial<Record<number, string | null>>;
export type ExtractionEvent = Progress | { type: "log"; message: string };

export type Result =
  | ({ status: "completed"; path: string } & (
    { cues: Cue[]; source_digest: string; review_error?: never } |
    { cues?: never; source_digest?: never; review_error: unknown }
  ))
  | { status: "cancelled" };

export const loadSettings = () => invoke<Settings>("extraction_settings");
export const openVideos = (fileTypeLabel: string) => invoke<VideoSource[]>("open_videos", { fileTypeLabel });
export const loadLocales = () => invoke<unknown[]>("load_locales");
export const saveLocale = (locale: string) => invoke<string>("set_locale", { locale });
export const saveDefaults = (options: Partial<Options>) => invoke<Settings>("save_defaults", { options });
export const setOutputDirectory = (choose: boolean) => invoke<Settings | null>("set_output_directory", { choose });
export const exportReview = (id: number, source: string, sourceDigest: string, edits: CueEdits, fileTypeLabel: string) =>
  invoke<string | null>("export_review", { id, source, sourceDigest, edits, fileTypeLabel });
export const previewFrame = (id: number, frame: number) => invoke<Preview>("preview_frame", { id, frame });
export const previewDimensions = (id: number) => invoke<{ width: number; height: number }>("preview_dimensions", { id });
export const cancelExtraction = (id: number, attempt: number) => invoke<void>("cancel_extraction", { id, attempt });
export const removeVideo = (id: number) => invoke<void>("remove_video", { id });
export const revealFile = (id: number, subtitle: boolean) => invoke<void>("reveal_file", { id, subtitle });

export function extract(id: number, attempt: number, options: Options, region: Region | null,
  outputDirectory: string | null, onEvent: (event: ExtractionEvent) => void) {
  return invoke<Result>("extract", { id, attempt, options, region, outputDirectory, onEvent: new Channel(onEvent) });
}
