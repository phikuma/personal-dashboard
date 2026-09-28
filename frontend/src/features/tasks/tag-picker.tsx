import { useState } from "react"
import { CheckIcon, PlusIcon, TagIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { useCreateTag, useTags } from "@/features/tags/api"

type Props = { value: string[]; onChange: (tagIds: string[]) => void; disabled?: boolean }

export function TagPicker({ value, onChange, disabled }: Props) {
  const { data: tags = [] } = useTags()
  const createTag = useCreateTag()
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState("")
  const selected = tags.filter((t) => value.includes(t.id))
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id])
  const trimmed = search.trim()
  const exists = tags.some((t) => t.name === trimmed)

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {selected.map((tag) => (
        <span
          key={tag.id}
          className="flex items-center gap-1 rounded-md bg-muted px-2 py-0.5 text-xs"
          style={tag.color ? { color: tag.color, backgroundColor: `${tag.color}1a` } : undefined}
        >
          {tag.name}
          {!disabled && (
            <button type="button" aria-label={`移除标签 ${tag.name}`} onClick={() => toggle(tag.id)}>
              <XIcon className="size-3" />
            </button>
          )}
        </span>
      ))}
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button variant="ghost" size="xs" disabled={disabled} className="text-muted-foreground">
            <TagIcon />
            {selected.length === 0 && "标签"}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-56 p-0">
          <Command>
            <CommandInput placeholder="搜索或新建标签" value={search} onValueChange={setSearch} />
            <CommandList>
              <CommandEmpty>没有匹配的标签</CommandEmpty>
              <CommandGroup>
                {tags.map((tag) => (
                  <CommandItem key={tag.id} value={tag.name} onSelect={() => toggle(tag.id)}>
                    <span className="size-2 rounded-full bg-muted-foreground" style={tag.color ? { backgroundColor: tag.color } : undefined} />
                    {tag.name}
                    {value.includes(tag.id) && <CheckIcon className="ml-auto" />}
                  </CommandItem>
                ))}
                {trimmed && !exists && (
                  <CommandItem
                    value={`__create__${trimmed}`}
                    onSelect={() =>
                      createTag.mutate(
                        { name: trimmed },
                        {
                          onSuccess: (tag) => {
                            onChange([...value, tag.id])
                            setSearch("")
                          },
                        },
                      )
                    }
                  >
                    <PlusIcon />
                    新建标签「{trimmed}」
                  </CommandItem>
                )}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  )
}
