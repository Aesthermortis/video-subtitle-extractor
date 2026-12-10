import { useRef, useState } from "react";
import type { PointerEvent } from "react";
import { ContextMenu, useContextMenu } from "./context-menu";
import type { Preview, Region } from "./engine";
import { Icon } from "./icon";
import type { Translate } from "./localization";
import {
  clamp, edges, fullRegion, lowerRegion, moveRegion, regionBetween, resizeRegion, upperRegion, validRegion,
} from "./region";
import type { Edge, Point } from "./region";

type Props = {
  preview: Preview;
  position: number;
  region: Region | null;
  disabled: boolean;
  seeking: boolean;
  t: Translate;
  onSeek: (frame: number) => void;
  onRegion: (region: Region | null) => void;
};

type Drag = {
  pointer: number;
  origin: Point;
  region: Region | null;
  edge?: Edge;
};

const regionLabels = ["left", "top", "right", "bottom"] as const;
const directions: Record<string, Point> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

function time(seconds: number, showHours: boolean) {
  const whole = Math.max(0, Math.floor(seconds));
  const parts = [Math.floor(whole / 60) % 60, whole % 60];
  if (showHours) parts.unshift(Math.floor(whole / 3600));
  return parts
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
}

export function VideoPreview({ preview, position, region, disabled, seeking, t, onSeek, onRegion }: Props) {
  const drag = useRef<Drag | null>(null);
  const [draft, setDraft] = useState<Region | null>(null);
  const [invalid, setInvalid] = useState(false);
  const coordinates = useRef<HTMLDialogElement>(null);
  const menu = useContextMenu();
  const { video } = preview;
  const duration = video.frame_count / video.fps;
  const showHours = duration >= 3600;
  const current = draft ?? region;
  const full = fullRegion(video);
  const isFull = region?.every((value, index) => value === full[index]);
  const extent = [video.width, video.height, video.width, video.height] as const;

  function location(event: PointerEvent<HTMLDivElement>): Point {
    const box = event.currentTarget.getBoundingClientRect();
    const x = clamp((event.clientX - box.left) / box.width, 0, 1);
    const y = clamp((event.clientY - box.top) / box.height, 0, 1);
    return [Math.round(x * video.width), Math.round(y * video.height)];
  }

  function bounds(event: PointerEvent<HTMLDivElement>) {
    const gesture = drag.current;
    if (!gesture || gesture.pointer !== event.pointerId) return null;
    const point = location(event);
    if (!gesture.region) return regionBetween(gesture.origin, point);
    const delta: Point = [point[0] - gesture.origin[0], point[1] - gesture.origin[1]];
    return gesture.edge
      ? resizeRegion(gesture.region, gesture.edge, delta, video)
      : moveRegion(gesture.region, delta, video);
  }

  function stopDrag() {
    drag.current = null;
    setDraft(null);
  }

  return (
    <>
      <div className="viewer" aria-busy={seeking}>
        <div className="preview-surface">
          <div className="video-frame" tabIndex={0} role="group" aria-label={t("previewFrame")}
            aria-describedby="region-keyboard"
            onContextMenu={(event) => {
              event.preventDefault();
              if (!disabled) menu.open({ x: event.clientX, y: event.clientY });
            }}
            onKeyDown={(event) => {
              if (disabled) return;
              if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
                event.preventDefault();
                menu.open();
              } else if (event.key === "Escape" && drag.current) {
                event.currentTarget.releasePointerCapture(drag.current.pointer);
                stopDrag();
              } else if (region && Object.hasOwn(directions, event.key)) {
                event.preventDefault();
                const [dx, dy] = directions[event.key];
                const step = event.shiftKey ? 10 : 1;
                onRegion(moveRegion(region, [step * dx, step * dy], video));
              }
            }}
            onPointerDown={(event) => {
              if (disabled || event.button !== 0 || drag.current) return;
              const target = event.target as HTMLElement;
              drag.current = {
                pointer: event.pointerId,
                origin: location(event),
                region: target.closest(".selection") ? region : null,
                edge: target.dataset.edge as Edge | undefined,
              };
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={(event) => {
              const next = bounds(event);
              if (next) setDraft(next);
            }}
            onPointerUp={(event) => {
              const next = bounds(event);
              if (next && validRegion(next, video)) onRegion(next);
              if (drag.current?.pointer === event.pointerId) stopDrag();
            }}
            onLostPointerCapture={(event) => {
              if (drag.current?.pointer === event.pointerId) stopDrag();
            }}>
            <img
              src={`data:image/jpeg;base64,${preview.image}`}
              alt={t("videoFrame", { frame: preview.frame + 1, video: video.name })}
              draggable={false}
            />
            {current && (
              <div className="selection" aria-hidden="true" style={{
                left: `${100 * current[0] / video.width}%`,
                top: `${100 * current[1] / video.height}%`,
                width: `${100 * (current[2] - current[0]) / video.width}%`,
                height: `${100 * (current[3] - current[1]) / video.height}%`,
              }}>
                {edges.map((edge) => <span className="region-handle" data-edge={edge} key={edge} />)}
              </div>
            )}
          </div>
          <span className="visually-hidden" id="region-keyboard">{t("regionKeyboard")}</span>
          <div className="seek">
            <button type="button" className="icon-button" aria-label={t("previousFrame")} title={t("previousFrame")}
              disabled={disabled || position === 0} onClick={() => onSeek(position - 1)}>
              <Icon name="previous" />
            </button>
            <time>{time(position / video.fps, showHours)}</time>
            <input type="range" min={0} max={video.frame_count - 1} value={position}
              aria-label={t("previewFrame")} aria-valuetext={t("frameNumber", { frame: position + 1 })}
              disabled={disabled} onChange={(event) => onSeek(event.currentTarget.valueAsNumber)} />
            <time>{time(duration, showHours)}</time>
            <button type="button" className="icon-button" aria-label={t("nextFrame")} title={t("nextFrame")}
              disabled={disabled || position === video.frame_count - 1} onClick={() => onSeek(position + 1)}>
              <Icon name="next" />
            </button>
            <button type="button" className="icon-button" ref={menu.button} disabled={disabled}
              aria-label={t("regionActions")} title={t("regionActions")}
              aria-haspopup="menu" aria-controls={menu.id} aria-expanded={menu.expanded}
              popoverTarget={menu.id} popoverTargetAction="toggle"><Icon name="more" /></button>
            <ContextMenu menu={menu} label={t("regionActions")} actions={[
              { label: t("lowerRegion"), icon: "bottomRegion", run: () => onRegion(lowerRegion(video)) },
              { label: t("upperRegion"), icon: "topRegion", run: () => onRegion(upperRegion(video)) },
              { label: t("fullRegion"), icon: "fullFrame", run: () => onRegion(fullRegion(video)) },
              { label: t("editCoordinates"), icon: "coordinates", run: () => {
                coordinates.current?.querySelector("form")?.reset();
                coordinates.current?.showModal();
              } },
              { label: t("clearRegion"), icon: "close", run: () => onRegion(null), disabled: !region, separated: true },
            ]} />
          </div>
        </div>
      </div>
      <span className="visually-hidden region-description" aria-live="polite">
        {isFull ? t("fullRegion") : region
          ? t("regionPosition", { left: region[0], top: region[1], right: region[2], bottom: region[3] })
          : t("automaticRegion")}
      </span>

      <dialog ref={coordinates} className="coordinate-dialog" aria-labelledby="coordinate-title"
        onClose={() => setInvalid(false)}>
        <form onSubmit={(event) => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          const next = regionLabels.map((label) => Number(fields.get(label))) as Region;
          if (!validRegion(next, video)) {
            setInvalid(true);
            return;
          }
          onRegion(next);
          coordinates.current?.close();
        }}>
          <h2 id="coordinate-title">{t("editCoordinates")}</h2>
          <div className="coordinate-grid">
            {(region ?? full).map((value, index) => (
              <label className="option" key={regionLabels[index]}>{t(regionLabels[index])}
                <input type="number" name={regionLabels[index]} min={0} max={extent[index]}
                  defaultValue={value} required />
              </label>
            ))}
          </div>
          {invalid && <p className="coordinate-error" role="alert">{t("invalidRegion")}</p>}
          <div className="dialog-actions">
            <button type="button" onClick={() => coordinates.current?.close()}>{t("cancel")}</button>
            <button type="submit" className="primary">{t("apply")}</button>
          </div>
        </form>
      </dialog>
    </>
  );
}
