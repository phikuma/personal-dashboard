import type { ComponentProps, ElementType } from "react"
import ReactMarkdown, { type Components, type ExtraProps } from "react-markdown"
import remarkGfm from "remark-gfm"

import { cn } from "@/lib/utils"

/** A react-markdown renderer for `Tag` with base classes; drops the hast `node` prop. */
function styled<T extends ElementType>(Tag: T, base: string) {
  return function Styled({ node, className, ...props }: ComponentProps<T> & ExtraProps) {
    void node
    const Element = Tag as ElementType
    return <Element className={cn(base, className)} {...props} />
  }
}

const components: Components = {
  h1: styled("h3", "mt-3 mb-1.5 text-base font-semibold first:mt-0"),
  h2: styled("h4", "mt-3 mb-1.5 text-sm font-semibold first:mt-0"),
  h3: styled("h5", "mt-2 mb-1 text-sm font-medium first:mt-0"),
  p: styled("p", "my-1.5 first:mt-0 last:mb-0"),
  ul: styled("ul", "my-1.5 list-disc pl-5"),
  ol: styled("ol", "my-1.5 list-decimal pl-5"),
  li: styled("li", "my-0.5"),
  blockquote: styled("blockquote", "my-1.5 border-l-2 pl-3 text-muted-foreground"),
  code: styled("code", "rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]"),
  pre: styled("pre", "my-2 overflow-x-auto rounded-md bg-muted p-2 text-xs [&_code]:bg-transparent [&_code]:p-0"),
  th: styled("th", "border px-2 py-1 text-left font-medium"),
  td: styled("td", "border px-2 py-1 align-top"),
  hr: styled("hr", "my-3"),
  a: ({ node, ...props }) => {
    void node
    return <a className="text-primary underline underline-offset-2" target="_blank" rel="noreferrer" {...props} />
  },
  table: ({ node, ...props }) => {
    void node
    return (
      <div className="my-2 overflow-x-auto">
        <table className="w-full border-collapse text-xs" {...props} />
      </div>
    )
  },
}

/** Compact Markdown for agent reports; links open in a new tab. */
export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn("text-sm leading-relaxed break-words", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {children}
      </ReactMarkdown>
    </div>
  )
}
