// Reordering a queue proposal (docs/specs/06-web-queues-connectors-report.md):
// the order a person confirms lists the proposal's tasks, each once (SPEC
// section 9, "Queues"). A task moves by drag, or with its Up and Down buttons
// from the keyboard. Only the order of the list changes: nothing here moves a
// task between states, and the order reaches the log only when the person signs
// the `queue.confirmed` draft with the passkey.

import { useState } from "react";

import { type Locale, type Translate, taskStateTitle } from "./i18n";
import { shortId } from "./present";
import { Button } from "./ui";

// A task in the list: its title and, where the page knows it, its computed state.
export interface OrderedTask {
  id: string;
  title: string;
  state?: string;
}

// `order` with the task at `from` moved to `to`; out of range leaves it as it is.
export function moved(order: readonly string[], from: number, to: number): string[] {
  const out = [...order];
  if (from < 0 || from >= out.length || to < 0 || to >= out.length || from === to) {
    return out;
  }
  const [task] = out.splice(from, 1);
  out.splice(to, 0, task!);
  return out;
}

export function QueueOrder(props: {
  tasks: readonly OrderedTask[];
  order: readonly string[];
  onChange: (order: string[]) => void;
  disabled?: boolean;
  locale: Locale;
  t: Translate;
}) {
  const { tasks, order, onChange, disabled, locale, t } = props;
  const [dragged, setDragged] = useState<number | null>(null);
  const byId = new Map(tasks.map((task) => [task.id, task]));
  return (
    <ol className="queue-order" data-testid="queue-order">
      {order.map((taskId, index) => {
        const task = byId.get(taskId);
        const title = task?.title ?? shortId(taskId);
        return (
          <li
            key={taskId}
            data-testid="queued"
            data-task={shortId(taskId)}
            draggable={!disabled}
            className={dragged === index ? "dragging" : undefined}
            onDragStart={(e) => {
              setDragged(index);
              e.dataTransfer?.setData("text/plain", taskId);
            }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (dragged !== null) {
                onChange(moved(order, dragged, index));
              }
              setDragged(null);
            }}
            onDragEnd={() => setDragged(null)}
          >
            <span className="queue-title">{title}</span>
            {task?.state !== undefined && (
              <span className="state" data-state={task.state}>
                {taskStateTitle(locale, task.state)}
              </span>
            )}
            <span className="queue-moves">
              <Button
               
                disabled={disabled || index === 0}
                aria-label={t("queue.moveUp", { title })}
                onClick={() => onChange(moved(order, index, index - 1))}
              >
                ↑
              </Button>
              <Button
               
                disabled={disabled || index === order.length - 1}
                aria-label={t("queue.moveDown", { title })}
                onClick={() => onChange(moved(order, index, index + 1))}
              >
                ↓
              </Button>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
