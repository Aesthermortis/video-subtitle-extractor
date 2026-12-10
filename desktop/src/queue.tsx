import { ContextMenu, useContextMenu } from "./context-menu";
import { Icon } from "./icon";
import type { Translate } from "./localization";
import type { Task } from "./use-queue";

type Props = {
  tasks: Task[];
  selectedId?: number;
  running: boolean;
  percent: Intl.NumberFormat;
  t: Translate;
  onSelect: (id: number) => void;
  onConfigure: (id: number) => void;
  onReset: (id: number) => void;
  onRemove: (id: number) => void;
  onReveal: (id: number, subtitle: boolean) => void;
};

function QueueRow({ task, number, selected, running, percent, t, onSelect, onConfigure, onReset, onRemove, onReveal }:
  Pick<Props, "t" | "running" | "percent" | "onSelect" | "onConfigure" | "onReset" | "onRemove" | "onReveal">
  & { task: Task; number: number; selected: boolean }) {
  const menu = useContextMenu();
  const label = t("fileActions", { video: task.name });

  return (
    <tr className={selected ? "selected" : undefined}
      onClick={(event) => {
        if (!(event.target as Element).closest("button")) onSelect(task.id);
      }}
      onContextMenu={(event) => {
        event.preventDefault();
        menu.open({ x: event.clientX, y: event.clientY });
      }}>
      <td className="row-number">{number}</td>
      <td>
        <button type="button" className="queue-file" aria-current={selected ? "true" : undefined}
          title={task.name} onClick={() => onSelect(task.id)}>{task.name}</button>
      </td>
      <td>
        <div className="queue-progress">
          <progress max={100} value={task.progress} aria-label={t("progress")} />
          <span aria-hidden="true">{percent.format(task.progress / 100)}</span>
        </div>
      </td>
      <td className={`queue-status ${task.status}`}>{t(task.status)}</td>
      <td>
        <button type="button" className="icon-button" aria-label={label} title={label}
          aria-haspopup="menu" aria-controls={menu.id} aria-expanded={menu.expanded}
          ref={menu.button} popoverTarget={menu.id} popoverTargetAction="toggle"><Icon name="more" /></button>
        <ContextMenu menu={menu} label={label} actions={[
          { label: t("taskOptions"), icon: "taskOptions", run: () => onConfigure(task.id),
            disabled: task.removing || task.status === "running" || task.status === "cancelling" },
          { label: t("showVideoFolder"), icon: "folder", run: () => onReveal(task.id, false) },
          { label: t("showSubtitleFolder"), icon: "subtitleFile", title: task.result,
            run: () => onReveal(task.id, true), disabled: !task.result },
          { label: t("resetTask"), icon: "reset",
            run: () => onReset(task.id), disabled: running || task.removing || task.status === "pending" },
          { label: t("removeVideo"), icon: "trash", run: () => onRemove(task.id),
            disabled: running || task.removing, separated: true, destructive: true },
        ]} />
      </td>
    </tr>
  );
}

export function ExtractionQueue({ tasks, selectedId, running, t, ...rowActions }: Props) {
  if (!tasks.length) return <p className="panel-empty">{t("queueEmpty")}</p>;
  return (
      <div className="queue">
        <table>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">{t("file")}</th>
              <th scope="col">{t("progress")}</th>
              <th scope="col">{t("status")}</th>
              <th scope="col"><span className="visually-hidden">{t("taskOptions")}</span></th>
            </tr>
          </thead>
          <tbody>
            {tasks.map((task, index) => <QueueRow key={task.id} task={task} number={index + 1} selected={task.id === selectedId}
              running={running} t={t} {...rowActions} />)}
          </tbody>
        </table>
      </div>
  );
}
