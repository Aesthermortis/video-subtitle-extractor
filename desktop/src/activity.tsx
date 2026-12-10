import { useLayoutEffect, useRef } from "react";
import type { ReactNode } from "react";
import { Icon } from "./icon";
import type { Translate } from "./localization";
import type { LogEntry } from "./use-queue";

export type ActivityTab = "queue" | "logs";
const tabs: ActivityTab[] = ["queue", "logs"];

export function ActivityPanel({ tab, choose, close, logs, children, t }: {
  tab: ActivityTab;
  choose: (tab: ActivityTab) => void;
  close: () => void;
  logs: LogEntry[];
  children: ReactNode;
  t: Translate;
}) {
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    if (tab === "logs" && follow.current && log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [tab, logs]);

  return (
    <section className="activity" id="activity" aria-label={t("activity")}>
      <header className="activity-header">
        <div role="tablist" aria-label={t("activity")}>
          {tabs.map((name) => <button key={name} type="button" role="tab" id={`tab-${name}`}
            aria-selected={tab === name} aria-controls={`panel-${name}`} tabIndex={tab === name ? 0 : -1}
            onClick={() => choose(name)} onKeyDown={(event) => {
              const next = {
                Home: "queue", End: "logs",
                ArrowLeft: name === "queue" ? "logs" : "queue",
                ArrowRight: name === "queue" ? "logs" : "queue",
              }[event.key] as ActivityTab | undefined;
              if (!next) return;
              event.preventDefault();
              choose(next);
              document.getElementById(`tab-${next}`)?.focus();
            }}>
            <Icon name={name} />{t(name)}
          </button>)}
        </div>
        <button type="button" className="icon-button plain" aria-label={t("hideActivity")} title={t("hideActivity")}
          onClick={close}><Icon name="close" /></button>
      </header>
      <div role="tabpanel" className="activity-body" id="panel-queue" aria-labelledby="tab-queue"
        tabIndex={0} hidden={tab !== "queue"}>{children}</div>
      <div role="tabpanel" className="activity-body logs" id="panel-logs" aria-labelledby="tab-logs"
        tabIndex={0} hidden={tab !== "logs"} ref={log} onScroll={(event) => {
          const node = event.currentTarget;
          if (!node.hidden) follow.current = node.scrollHeight - node.clientHeight - node.scrollTop < 24;
        }}>
        {logs.length ? <ol aria-label={t("logs")}>
          {logs.map(({ id, video, message }) => <li key={id}><bdi>{video}</bdi><span>{message}</span></li>)}
        </ol> : <p className="panel-empty">{t("logsEmpty")}</p>}
      </div>
    </section>
  );
}
