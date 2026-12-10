import { useRef } from "react";

type Props = {
  label: string;
  controls: string;
  axis: "horizontal" | "vertical";
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
};

export function Splitter({ label, controls, axis, value, min, max, onChange }: Props) {
  const drag = useRef<{ pointer: number; coordinate: number; value: number; span: number } | null>(null);
  const horizontal = axis === "horizontal";
  const clamp = (next: number) => Math.min(max, Math.max(min, Math.round(next)));

  return (
    <div className="splitter" role="separator" aria-label={label} aria-controls={controls} tabIndex={0}
      aria-orientation={axis} aria-valuenow={value} aria-valuemin={min} aria-valuemax={max}
      onPointerDown={(event) => {
        if (event.button !== 0 || !event.currentTarget.parentElement) return;
        const handle = event.currentTarget;
        const bounds = handle.parentElement!.getBoundingClientRect();
        const rtl = !horizontal && getComputedStyle(handle).direction === "rtl";
        drag.current = {
          pointer: event.pointerId, value,
          coordinate: horizontal ? event.clientY : event.clientX,
          span: horizontal ? bounds.height : bounds.width * (rtl ? -1 : 1),
        };
        handle.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        const start = drag.current;
        if (!start || start.pointer !== event.pointerId) return;
        const coordinate = horizontal ? event.clientY : event.clientX;
        onChange(clamp(start.value + 100 * (start.coordinate - coordinate) / start.span));
      }}
      onLostPointerCapture={() => { drag.current = null; }}
      onKeyDown={(event) => {
        const rtl = !horizontal && getComputedStyle(event.currentTarget).direction === "rtl";
        const increase = horizontal ? "ArrowUp" : rtl ? "ArrowRight" : "ArrowLeft";
        const decrease = horizontal ? "ArrowDown" : rtl ? "ArrowLeft" : "ArrowRight";
        const next = {
          [increase]: value + 3, [decrease]: value - 3, Home: min, End: max,
        }[event.key];
        if (next === undefined) return;
        event.preventDefault();
        onChange(clamp(next));
      }} />
  );
}
