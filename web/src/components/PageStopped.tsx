import type { ErrorComponentProps } from "@tanstack/react-router";
import { Empty } from "./ui";

/** What stands in place of a page that stopped on an error: the page alone, so the menu and the search stay to leave it by. */
export function PageStopped({ error }: ErrorComponentProps) {
  return (
    <div data-page-stopped="">
      <Empty>
        This page stopped on an error, and the rest of the site is as it was. The error: {(error instanceof Error ? error.message : String(error)).slice(0, 300)}
      </Empty>
    </div>
  );
}
