import type { Cue, CueEdits, ProvisionalCue } from "./engine";

type Draft = { cueId: number; text: string };

export type SubtitleDocument = {
  id: number;
  cues: Cue[];
  edits: CueEdits;
  savedEdits: CueEdits;
  invalidDrafts: Partial<Record<number, string>>;
  draft?: Draft;
  composing?: boolean;
  history: { cueId: number; previous: CueEdits[number] }[];
  saving?: boolean;
} & (
  | { state: "live"; provisional: ProvisionalCue | null }
  | { state: "incomplete" }
  | { state: "published"; sourceDigest: string }
);

function hasInvalidDraft(document: SubtitleDocument) {
  return Object.keys(document.invalidDrafts).some((key) => document.edits[Number(key)] !== null);
}

export function hasUnsavedChanges(document?: SubtitleDocument) {
  if (!document) return false;
  const { edits, savedEdits } = document;
  const keys = Object.keys(edits);
  return !!document.composing || !!document.draft || hasInvalidDraft(document)
    || keys.length !== Object.keys(savedEdits).length
    || keys.some((key) => edits[Number(key)] !== savedEdits[Number(key)]);
}

export function canSave(document?: SubtitleDocument) {
  return document?.state === "published" && !document.saving
    && !hasInvalidDraft(document) && !document.composing && !document.draft && hasUnsavedChanges(document);
}

export function editedCues(document: SubtitleDocument): Cue[] {
  const cues = [];
  for (const [index, cue] of document.cues.entries()) {
    const text = document.edits[index];
    if (text !== null) {
      cues.push(text === undefined ? cue : { ...cue, text });
    }
  }
  return cues;
}

export function withCueEdit(edits: CueEdits, cueId: number, value: CueEdits[number]) {
  const next = { ...edits };
  if (value === undefined) {
    delete next[cueId];
  } else {
    next[cueId] = value;
  }
  return next;
}

export function editCue(document: SubtitleDocument, cueId: number, value: CueEdits[number]): SubtitleDocument {
  const invalidDrafts = { ...document.invalidDrafts };
  if (value !== null) {
    delete invalidDrafts[cueId];
  }
  const base = { ...document, draft: undefined, invalidDrafts };
  const previous = document.edits[cueId];
  const next = value === document.cues[cueId].text ? undefined : value;
  if (value === undefined || previous === next) {
    return base;
  }
  return {
    ...base,
    edits: withCueEdit(document.edits, cueId, next),
    history: [...document.history, { cueId, previous }],
  };
}

export function settleDraft(document: SubtitleDocument): SubtitleDocument {
  if (document.composing || !document.draft) return document;
  const { cueId, text } = document.draft;
  const trimmed = text.trimEnd();
  if (trimmed && trimmed.split("\n").every((line) => !!line.trim())) {
    return editCue(document, cueId, trimmed);
  }
  return {
    ...document, draft: undefined,
    invalidDrafts: { ...document.invalidDrafts, [cueId]: text },
  };
}

export function interrupt(document: SubtitleDocument): SubtitleDocument {
  if (document.state !== "live") return document;
  const { provisional: _provisional, ...retained } = document;
  return { ...retained, state: "incomplete", saving: false };
}
