import type { ComponentProps } from "react";
import { Icon } from "./icon";

export function Select({ className, ...props }: ComponentProps<"select">) {
  return (
    <span className={className ? `select-field ${className}` : "select-field"}>
      <select {...props} />
      <Icon name="down" />
    </span>
  );
}
