import { upstreamWords } from "../text";

/** An asset or a pipeline this site has no page of: its name, what it is of, and its whole ID when pointed at. */
export function Upstream({ id }: { id: string }) {
  const { name, from, kind } = upstreamWords(id);
  return (
    <span className="block min-w-0" title={id}>
      <span className="block text-[13.5px] font-medium text-ink [overflow-wrap:anywhere]">{name}</span>
      {from && (
        <span className="block text-[12px] text-ink-3 [overflow-wrap:anywhere]">
          {kind === "Pipeline" ? from : `${kind} from ${from}`}
        </span>
      )}
    </span>
  );
}
