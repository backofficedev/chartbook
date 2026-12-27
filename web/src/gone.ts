/** Whether a pipeline made this once and its newest snapshot does not have it. A review's own `current` is another thing: whether it is of what is there now. */
export const isGone = (r: { kind: string; current?: boolean }): boolean => r.current === false && r.kind !== "Review";
