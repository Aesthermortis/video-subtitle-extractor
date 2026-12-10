const shapes = {
  previous: <path d="m10.25 3.5-4.5 4.5 4.5 4.5" />,
  next: <path d="m5.75 3.5 4.5 4.5-4.5 4.5" />,
  down: <path d="m3.5 5.75 4.5 4.5 4.5-4.5" />,
  close: <path d="m4 4 8 8m0-8-8 8" />,
  extraction: <path d="M2.5 3.5h11v9h-11zm0 6h11m-8 0v3" />,
  settings: <path d="m6.8 2-.3 1.5-1.6.9-1.5-.5-1.2 2.1 1.2 1v2l-1.2 1 1.2 2.1 1.5-.5 1.6.9.3 1.5h2.4l.3-1.5 1.6-.9 1.5.5 1.2-2.1-1.2-1V7l1.2-1-1.2-2.1-1.5.5-1.6-.9L9.2 2Zm3.1 6a1.9 1.9 0 1 1-3.8 0 1.9 1.9 0 0 1 3.8 0Z" />,
  taskOptions: <path d="M2.5 5h4m4 0h3m-11 6h2m4 0h5m-3-6a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm-2 6a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z" />,
  queue: <path d="M6 4h7M6 8h7m-7 4h7m-10-8h.1M3 8h.1M3 12h.1" />,
  logs: <path d="M2.5 3.5h11v9h-11zm2.5 3 2 1.5-2 1.5M9 10h2" />,
  more: (
    <g fill="currentColor" stroke="none">
      <circle cx="3.5" cy="8" r="1.15" />
      <circle cx="8" cy="8" r="1.15" />
      <circle cx="12.5" cy="8" r="1.15" />
    </g>
  ),
  play: <path d="M5 3.2v9.6L13.5 8Z" fill="currentColor" stroke="none" />,
  stop: <rect x="3.75" y="3.75" width="8.5" height="8.5" rx="1" fill="currentColor" stroke="none" />,
  folder: <path d="M2.75 3.5h3.5l1.5 1.5h5.5a1 1 0 0 1 1 1v5.5a1 1 0 0 1-1 1H2.75a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1Z" />,
  subtitleFile: <path d="M4.5 2h5l3 3v8a1 1 0 0 1-1 1h-7a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Zm5 0v3h3m-6 3.5h3m-3 2.5h3" />,
  reset: <path d="M3 2.5v3.75h3.75M3.3 6a5.2 5.2 0 1 1-.2 3.4" />,
  trash: <path d="M2.5 4.5h11m-8 0V3h5v1.5m-7 0 .75 8.25A1.4 1.4 0 0 0 5.6 14h4.8a1.4 1.4 0 0 0 1.35-1.25l.75-8.25M6.5 7v4.5m3-4.5v4.5" />,
  edit: <path d="m3 10.5 7.7-7.7a1.5 1.5 0 0 1 2.1 2.1L5.1 12.6 2.5 13.5Zm6.3-6.3 2.1 2.1" />,
  undo: <path d="M6 3.5 2.5 7 6 10.5M2.5 7h7a4 4 0 0 1 4 4v1.5" />,
  save: <path d="M3 2.5h8l2.5 2.5V13a.5.5 0 0 1-.5.5H3a.5.5 0 0 1-.5-.5V3a.5.5 0 0 1 .5-.5Zm2 0V6h5V2.5m-5 11V9h6v4.5" />,
  bottomRegion: <path d="M4 3h8a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm.5 7.5h7" />,
  topRegion: <path d="M4 3h8a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm.5 2.5h7" />,
  fullFrame: <path d="M3 6V3h3m4 0h3v3m0 4v3h-3m-4 0H3v-3" />,
  coordinates: <path d="M2.5 5V2.5H5m6 0h2.5V5m0 6v2.5H11m-6 0H2.5V11M5 8h6M8 5v6" />,
};

export type IconName = keyof typeof shapes;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false"
      fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      {shapes[name]}
    </svg>
  );
}
