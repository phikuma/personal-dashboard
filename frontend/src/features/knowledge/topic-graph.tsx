import { useEffect, useMemo, useRef, useState } from "react"
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type SimulationNodeDatum } from "d3-force"
import { select } from "d3-selection"
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from "d3-zoom"

import { cn } from "@/lib/utils"
import type { OverviewTopic, TopicEdge } from "@/features/knowledge/api"

type Node = SimulationNodeDatum & { id: string; r: number; topic: OverviewTopic }
type Link = { source: Node; target: Node; weight: number }

// Labels always shown for the biggest topics (recent activity first, then size); the rest on hover.
// They keep one on-screen size at any zoom, so a fitted phone view stays readable.
const labelCount = (width: number) => (width < 500 ? 6 : 10)
const FONT = 11
const labelWidth = (name: string) => name.length * FONT + 8

function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const observer = new ResizeObserver(([entry]) =>
      setSize({ width: Math.round(entry.contentRect.width), height: Math.round(entry.contentRect.height) }),
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [ref, size] as const
}

/** Static force layout. Nodes go in by id, so d3's initial placement (and roughly the result)
 * stays the same when the window changes and only the sizes shift. */
function layout(topics: OverviewTopic[], edges: TopicEdge[], width: number, height: number) {
  const top = Math.max(...topics.map((t) => t.activity), 0)
  const biggest = Math.max(...topics.map((t) => t.task_count), 1)
  const nodes: Node[] = [...topics]
    .sort((a, b) => a.id.localeCompare(b.id))
    .map((topic) => ({
      id: topic.id,
      topic,
      // Quiet topics stay small but still show how much is on them.
      r: topic.activity > 0 && top > 0 ? 8 + Math.sqrt(topic.activity / top) * 22 : 3.5 + Math.sqrt(topic.task_count / biggest) * 5,
    }))
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const links: Link[] = edges
    .filter((e) => byId.has(e.source) && byId.has(e.target))
    .map((e) => ({ source: byId.get(e.source)!, target: byId.get(e.target)!, weight: e.weight }))
  const heaviest = Math.max(...links.map((l) => l.weight), 1)
  const sim = forceSimulation(nodes)
    .force("link", forceLink<Node, Link>(links).distance((l) => 70 + l.source.r + l.target.r).strength((l) => 0.1 + (0.5 * l.weight) / heaviest))
    .force("charge", forceManyBody<Node>().strength((n) => -120 - n.r * 12))
    .force("collide", forceCollide<Node>((n) => n.r + 10))
    .force("x", forceX(width / 2).strength(0.06))
    .force("y", forceY(height / 2).strength(0.09))
    .force("center", forceCenter(width / 2, height / 2))
    .stop()
  for (let i = 0; i < 300; i++) sim.tick()
  return { nodes, links, heaviest }
}

export function TopicGraph({ topics, edges, onOpen, className }: { topics: OverviewTopic[]; edges: TopicEdge[]; onOpen: (id: string) => void; className?: string }) {
  const [box, { width, height }] = useSize<HTMLDivElement>()
  const svg = useRef<SVGSVGElement>(null)
  const [transform, setTransform] = useState<ZoomTransform>(zoomIdentity)
  const behaviour = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null)
  const [hovered, setHovered] = useState<string | null>(null)

  const graph = useMemo(() => (width && height ? layout(topics, edges, width, height) : null), [topics, edges, width, height])

  useEffect(() => {
    const el = svg.current
    if (!el) return
    behaviour.current = zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.3, 3])
      .on("zoom", (event) => setTransform(event.transform))
    select(el).call(behaviour.current)
    return () => void select(el).on(".zoom", null)
  }, [])

  const labelled = useMemo(
    () =>
      new Set(
        [...topics]
          .sort((a, b) => b.activity - a.activity || b.task_count - a.task_count)
          .slice(0, labelCount(width))
          .map((t) => t.id),
      ),
    [topics, width],
  )

  // Fit everything, labels included, into view after each layout; never zoom in past 1.
  useEffect(() => {
    if (!graph || !svg.current || !behaviour.current || !graph.nodes.length) return
    // Labels are screen-sized, so their width in layout units depends on the scale being chosen:
    // fit the circles first, then again with the labels at that scale.
    const bounds = (scale: number) => {
      const xs = graph.nodes.flatMap((n) => [n.x! - n.r, n.x! + n.r + (scale && labelled.has(n.id) ? labelWidth(n.topic.name) / scale : 0)])
      const ys = graph.nodes.flatMap((n) => [n.y! - n.r, n.y! + n.r])
      return [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
    }
    const scaleFor = ([a, b, c, d]: number[]) => Math.min(1, (width - 32) / (b - a), (height - 48) / (d - c))
    const [x0, x1, y0, y1] = bounds(scaleFor(bounds(0)))
    const k = Math.max(0.35, scaleFor([x0, x1, y0, y1]))
    const fit = zoomIdentity.translate(width / 2 - (k * (x0 + x1)) / 2, (height - 16) / 2 - (k * (y0 + y1)) / 2).scale(k)
    select(svg.current).call(behaviour.current.transform, fit)
  }, [graph, labelled, width, height])
  const near = useMemo(() => {
    if (!hovered || !graph) return null
    const ids = new Set([hovered])
    for (const l of graph.links) {
      if (l.source.id === hovered) ids.add(l.target.id)
      if (l.target.id === hovered) ids.add(l.source.id)
    }
    return ids
  }, [hovered, graph])

  return (
    <div ref={box} className={cn("relative h-[460px] overflow-hidden rounded-lg border bg-card max-sm:h-[340px]", className)}>
      <svg ref={svg} width={width} height={height} className="block cursor-grab touch-none select-none active:cursor-grabbing" role="img" aria-label="主题图谱">
        {graph && (
          <g transform={transform.toString()}>
            {graph.links.map((l) => {
              const lit = near ? near.has(l.source.id) && near.has(l.target.id) : true
              return (
                <line
                  key={`${l.source.id}-${l.target.id}`}
                  x1={l.source.x}
                  y1={l.source.y}
                  x2={l.target.x}
                  y2={l.target.y}
                  className="stroke-muted-foreground"
                  strokeOpacity={lit ? 0.15 + (0.35 * l.weight) / graph.heaviest : 0.04}
                  strokeWidth={1 + (3 * l.weight) / graph.heaviest}
                />
              )
            })}
            {graph.nodes.map((n) => {
              const idle = n.topic.activity <= 0
              const dim = near && !near.has(n.id)
              const showLabel = labelled.has(n.id) || (near?.has(n.id) ?? false)
              return (
                <g
                  key={n.id}
                  transform={`translate(${n.x},${n.y})`}
                  role="button"
                  tabIndex={0}
                  aria-label={n.topic.name}
                  className="cursor-pointer outline-none"
                  opacity={dim ? 0.2 : 1}
                  onPointerEnter={() => setHovered(n.id)}
                  onPointerLeave={() => setHovered((h) => (h === n.id ? null : h))}
                  onFocus={() => setHovered(n.id)}
                  onBlur={() => setHovered(null)}
                  onClick={() => onOpen(n.id)}
                  onKeyDown={(e) => e.key === "Enter" && onOpen(n.id)}
                >
                  <circle
                    r={n.r}
                    className={cn(
                      idle ? "fill-muted-foreground/25" : n.topic.scope === "personal" ? "fill-amber-500/80" : "fill-sky-600/80 dark:fill-sky-500/80",
                      hovered === n.id && "stroke-foreground",
                    )}
                    strokeWidth={2}
                  />
                  {showLabel && (
                    <text
                      x={n.r + 4 / transform.k}
                      y={4 / transform.k}
                      className={cn("fill-foreground [paint-order:stroke] stroke-card", idle && "fill-muted-foreground")}
                      fontSize={FONT / transform.k}
                      strokeWidth={3 / transform.k}
                      fontWeight={labelled.has(n.id) && n.r > 16 ? 600 : 400}
                    >
                      {n.topic.name}
                    </text>
                  )}
                  <title>{n.topic.name}</title>
                </g>
              )
            })}
          </g>
        )}
      </svg>
      <div className="pointer-events-none absolute bottom-2 left-3 flex items-center gap-3 text-[11px] text-muted-foreground">
        <span className="flex items-center gap-1">
          <span className="size-2 rounded-full bg-sky-600/80" />
          工作
        </span>
        <span className="flex items-center gap-1">
          <span className="size-2 rounded-full bg-amber-500/80" />
          个人
        </span>
        <span className="flex items-center gap-1">
          <span className="size-2 rounded-full bg-muted-foreground/25" />
          近期没有动静
        </span>
      </div>
    </div>
  )
}

/** Twelve weeks of activity, oldest first. */
export function Sparkline({ weeks, className }: { weeks: number[]; className?: string }) {
  const w = 72
  const h = 20
  const top = Math.max(...weeks, 1)
  const step = w / Math.max(weeks.length - 1, 1)
  const points = weeks.map((v, i) => `${(i * step).toFixed(1)},${(h - 2 - (v / top) * (h - 4)).toFixed(1)}`).join(" ")
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className={cn("shrink-0 overflow-visible", className)} aria-hidden>
      <polyline points={points} fill="none" className="stroke-sky-600 dark:stroke-sky-500" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}
