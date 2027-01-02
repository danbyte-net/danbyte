/** A rack from above, its front at the bottom: the posts in its corners and
 * a server between them. `measure` draws the distance a field sets. */
function PostsPicture({ measure }: { measure: "front" | "depth" }) {
  const front = 34
  const rear = 12
  const [y0, y1] = measure === "front" ? [front, 46] : [rear, front]
  return (
    <svg
      viewBox="0 0 88 50"
      className="h-[50px] w-[88px] shrink-0 rounded-md border border-border bg-muted/40"
      aria-hidden
    >
      <rect
        x={20}
        y={4}
        width={48}
        height={42}
        fill="none"
        className="stroke-muted-foreground/60"
      />
      <rect
        x={28}
        y={rear}
        width={32}
        height={front - rear}
        className="fill-muted-foreground/25"
      />
      {[24, 61].flatMap((x) =>
        [rear - 2, front - 2].map((y) => (
          <rect
            key={`${x}-${y}`}
            x={x}
            y={y}
            width={3}
            height={4}
            className="fill-foreground"
          />
        ))
      )}
      <path
        d={`M44 ${y0}V${y1}M41 ${y0}h6M41 ${y1}h6`}
        fill="none"
        strokeWidth={1.5}
        className="stroke-primary"
      />
    </svg>
  )
}

/** What the two fields of a rack's posts measure, for behind an (i). */
export const POST_PICTURES = [
  {
    label: "Front rail",
    text: "From the front of the rack to the front posts.",
    picture: <PostsPicture measure="front" />,
  },
  {
    label: "Rail depth",
    text: "From the front posts to the rear posts.",
    picture: <PostsPicture measure="depth" />,
  },
]
