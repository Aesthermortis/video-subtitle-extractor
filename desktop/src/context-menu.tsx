import { Fragment, useId, useRef, useState } from "react";
import { Icon } from "./icon";
import type { IconName } from "./icon";

type Action = {
  label: string;
  icon: IconName;
  shortcut?: { label: string; keys: string };
  title?: string;
  run: () => void;
  disabled?: boolean;
  separated?: boolean;
  destructive?: boolean;
};

export function useContextMenu() {
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const cursor = useRef<{ x: number; y: number } | undefined>(undefined);
  const [expanded, setExpanded] = useState(false);

  function elements() {
    return Array.from(ref.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []);
  }

  function close(restoreFocus: boolean) {
    ref.current?.hidePopover();
    if (restoreFocus) button.current?.focus({ preventScroll: true });
  }

  function positionAndFocus() {
    const surface = ref.current;
    const box = button.current?.getBoundingClientRect();
    if (!surface || !box) return;
    const width = surface.offsetWidth;
    const height = surface.offsetHeight;
    const gap = 6;
    const side = box.left >= width + gap ? box.left - width - gap
      : box.right + width + gap <= window.innerWidth ? box.right + gap : undefined;
    const below = box.bottom + height + gap <= window.innerHeight;
    const point = cursor.current;
    let x = point?.x ?? side ?? box.right - width;
    let y = point ? (point.y + height + gap <= window.innerHeight ? point.y : point.y - height)
      : side !== undefined ? box.top : below ? box.bottom + gap : box.top - height - gap;
    const keepOnScreen = (value: number, extent: number) => Math.max(4, Math.min(value, extent - 4));
    x = keepOnScreen(x, window.innerWidth - width);
    y = keepOnScreen(y, window.innerHeight - height);
    if (x < box.right && x + width > box.left && y < box.bottom && y + height > box.top) {
      if (side !== undefined) x = side;
      else y = below ? box.bottom + gap : box.top - height - gap;
    }
    surface.style.left = `${x}px`;
    surface.style.top = `${y}px`;
    elements()[0]?.focus({ preventScroll: true });
  }

  function open(point?: { x: number; y: number }) {
    const surface = ref.current;
    if (!surface) return;
    cursor.current = point;
    if (surface.matches(":popover-open")) {
      positionAndFocus();
    } else {
      surface.showPopover({ source: button.current ?? undefined });
    }
  }

  function toggled(surface: HTMLDivElement) {
    const isOpen = surface.matches(":popover-open");
    setExpanded(isOpen);
    if (isOpen) positionAndFocus();
    else cursor.current = undefined;
  }

  return { id, ref, button, expanded, elements, open, close, toggled };
}

export function ContextMenu({ menu, label, actions }: {
  menu: ReturnType<typeof useContextMenu>;
  label: string;
  actions: Action[];
}) {
  return (
    <div className="context-menu" popover="auto" id={menu.id} ref={menu.ref}
      role="menu" aria-label={label}
      onToggle={(event) => menu.toggled(event.currentTarget)}
      onKeyDown={(event) => {
        const items = menu.elements();
        const index = items.indexOf(document.activeElement as HTMLButtonElement);
        const last = items.length - 1;
        const targets: Record<string, number> = {
          ArrowDown: index === last ? 0 : index + 1,
          ArrowUp: index <= 0 ? last : index - 1,
          Home: 0,
          End: last,
        };
        if (event.key === "Escape") {
          event.preventDefault();
          menu.close(true);
        } else if (event.key === "Tab") {
          menu.close(true);
        } else if (Object.hasOwn(targets, event.key)) {
          event.preventDefault();
          items[targets[event.key]]?.focus();
        }
      }}>
      {actions.map(({ label: text, icon, shortcut, title, run, disabled, separated, destructive }) => (
        <Fragment key={text}>
          {separated && <div role="separator" />}
          <button type="button" title={title} data-destructive={destructive || undefined}
            role="menuitem" tabIndex={-1} disabled={disabled} aria-keyshortcuts={shortcut?.keys}
            onClick={() => { menu.close(true); run(); }}>
            <Icon name={icon} />
            <span>{text}</span>
            {shortcut && <kbd className="context-shortcut" aria-hidden="true">{shortcut.label}</kbd>}
          </button>
        </Fragment>
      ))}
    </div>
  );
}
