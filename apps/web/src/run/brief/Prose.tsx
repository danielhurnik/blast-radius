/** A sentence from the model. Names in backticks are set in mono; anything else that looks like markup stays text. */
export function Prose({ children }: { children: string }) {
  return children.split(/`([^`]+)`/).map((part, index) =>
    index % 2 === 1 ? (
      <code key={index} className="font-mono text-[0.88em]">
        {part}
      </code>
    ) : (
      part
    ),
  );
}
