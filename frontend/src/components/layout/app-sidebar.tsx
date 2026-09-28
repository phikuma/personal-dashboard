import { useState } from "react"
import { NavLink, useLocation } from "react-router"
import {
  BotIcon,
  CalendarDaysIcon,
  CalendarIcon,
  CheckCheckIcon,
  ChevronRightIcon,
  FolderIcon,
  FolderPlusIcon,
  HardDriveIcon,
  HashIcon,
  InboxIcon,
  ListIcon,
  ListPlusIcon,
  PlusIcon,
  SettingsIcon,
  SquareKanbanIcon,
  SunIcon,
  SunriseIcon,
  TimerIcon,
  HistoryIcon,
  NetworkIcon,
  Trash2Icon,
  type LucideIcon,
} from "lucide-react"

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupAction,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { NameDialog } from "@/components/name-dialog"
import { useViewCounts } from "@/features/tasks/api"
import { FocusNavBadge } from "@/features/focus/focus-indicators"
import { useCreateFolder, useFolders, useLists } from "@/features/lists/api"
import { useTags } from "@/features/tags/api"
import { ListDialog } from "@/features/lists/list-dialog"
import { ListMenu } from "@/features/lists/list-menu"
import { FolderMenu } from "@/features/lists/folder-menu"
import { TagDialog } from "@/features/tags/tag-dialog"
import { TagMenu } from "@/features/tags/tag-menu"
import type { TaskList } from "@/lib/api/types"

type NavItem = { to: string; label: string; icon: LucideIcon; count?: number; prefix?: string }

function NavItemLink({ item, color }: { item: NavItem; color?: string | null }) {
  const { pathname } = useLocation()
  const { isMobile, setOpenMobile } = useSidebar()
  const Icon = item.icon
  return (
    <SidebarMenuButton
      asChild
      isActive={pathname === item.to || (!!item.prefix && pathname.startsWith(item.prefix))}
      tooltip={item.label}
    >
      <NavLink to={item.to} onClick={() => isMobile && setOpenMobile(false)}>
        <Icon style={color ? { color } : undefined} />
        <span className="truncate">{item.label}</span>
      </NavLink>
    </SidebarMenuButton>
  )
}

function ListItem({ list }: { list: TaskList }) {
  return (
    <SidebarMenuItem>
      <NavItemLink
        item={{ to: `/lists/${list.id}`, label: list.name, icon: list.view_mode === "kanban" ? SquareKanbanIcon : ListIcon }}
        color={list.color}
      />
      {list.open_count > 0 && <SidebarMenuBadge className="max-md:right-8 md:group-hover/menu-item:opacity-0">{list.open_count}</SidebarMenuBadge>}
      <ListMenu list={list} />
    </SidebarMenuItem>
  )
}

export function AppSidebar() {
  const { data: counts } = useViewCounts()
  const { data: lists = [] } = useLists()
  const { data: folders = [] } = useFolders()
  const { data: tags = [] } = useTags()
  const [listDialogOpen, setListDialogOpen] = useState(false)
  const [tagDialogOpen, setTagDialogOpen] = useState(false)
  const [folderDialogOpen, setFolderDialogOpen] = useState(false)
  const createFolder = useCreateFolder()

  const smartViews: NavItem[] = [
    { to: "/today", label: "今天", icon: SunIcon, count: counts?.today },
    { to: "/tomorrow", label: "明天", icon: SunriseIcon, count: counts?.tomorrow },
    { to: "/next7", label: "最近 7 天", icon: CalendarDaysIcon, count: counts?.next7 },
    { to: "/inbox", label: "收集箱", icon: InboxIcon, count: counts?.inbox },
  ]
  const userLists = lists.filter((l) => !l.is_inbox)
  const looseLists = userLists.filter((l) => !l.folder_id)

  return (
    <Sidebar collapsible="offcanvas">
      <SidebarHeader className="px-4 pt-4 pb-1 text-sm font-semibold tracking-tight">Dashboard</SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupContent>
            <SidebarMenu>
              {smartViews.map((item) => (
                <SidebarMenuItem key={item.to}>
                  <NavItemLink item={item} />
                  {!!item.count && <SidebarMenuBadge>{item.count}</SidebarMenuBadge>}
                </SidebarMenuItem>
              ))}
              <SidebarMenuItem>
                <NavItemLink item={{ to: "/calendar", label: "日历", icon: CalendarIcon }} />
              </SidebarMenuItem>
              <SidebarMenuItem>
                <NavItemLink item={{ to: "/files/drive", label: "云盘", icon: HardDriveIcon, prefix: "/files/" }} />
              </SidebarMenuItem>
              <SidebarMenuItem>
                <NavItemLink item={{ to: "/agent", label: "Agent", icon: BotIcon }} />
                {!!counts?.agent && <SidebarMenuBadge className="text-primary">{counts.agent}</SidebarMenuBadge>}
              </SidebarMenuItem>
              <SidebarMenuItem>
                <NavItemLink item={{ to: "/focus", label: "番茄专注", icon: TimerIcon }} />
                <FocusNavBadge />
              </SidebarMenuItem>
              <SidebarMenuItem>
                <NavItemLink item={{ to: "/overview", label: "总览", icon: NetworkIcon, prefix: "/topics/" }} />
              </SidebarMenuItem>
              <SidebarMenuItem>
                <NavItemLink item={{ to: "/review", label: "回顾", icon: HistoryIcon }} />
              </SidebarMenuItem>
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>清单</SidebarGroupLabel>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <SidebarGroupAction title="新建">
                <PlusIcon />
              </SidebarGroupAction>
            </DropdownMenuTrigger>
            <DropdownMenuContent side="right" align="start">
              <DropdownMenuItem onSelect={() => setListDialogOpen(true)}>
                <ListPlusIcon />
                新建清单
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setFolderDialogOpen(true)}>
                <FolderPlusIcon />
                新建文件夹
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <SidebarGroupContent>
            <SidebarMenu>
              {folders.map((folder) => {
                const inFolder = userLists.filter((l) => l.folder_id === folder.id)
                return (
                  <Collapsible key={folder.id} defaultOpen className="group/collapsible">
                    <SidebarMenuItem>
                      <CollapsibleTrigger asChild>
                        <SidebarMenuButton>
                          <FolderIcon />
                          <span className="truncate">{folder.name}</span>
                          <ChevronRightIcon className="ml-auto transition-transform group-data-[state=open]/collapsible:rotate-90" />
                        </SidebarMenuButton>
                      </CollapsibleTrigger>
                      <FolderMenu folder={folder} />
                      <CollapsibleContent>
                        <SidebarMenuSub className="mr-0 pr-0">
                          {inFolder.map((list) => (
                            <ListItem key={list.id} list={list} />
                          ))}
                        </SidebarMenuSub>
                      </CollapsibleContent>
                    </SidebarMenuItem>
                  </Collapsible>
                )
              })}
              {looseLists.map((list) => (
                <ListItem key={list.id} list={list} />
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>标签</SidebarGroupLabel>
          <SidebarGroupAction title="新建标签" onClick={() => setTagDialogOpen(true)}>
            <PlusIcon />
          </SidebarGroupAction>
          <SidebarGroupContent>
            <SidebarMenu>
              {tags.map((tag) => (
                <SidebarMenuItem key={tag.id}>
                  <NavItemLink item={{ to: `/tags/${tag.id}`, label: tag.name, icon: HashIcon }} color={tag.color} />
                  <TagMenu tag={tag} />
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <NavItemLink item={{ to: "/completed", label: "已完成", icon: CheckCheckIcon }} />
          </SidebarMenuItem>
          <SidebarMenuItem>
            <NavItemLink item={{ to: "/trash", label: "回收站", icon: Trash2Icon }} />
          </SidebarMenuItem>
          <SidebarMenuItem>
            <NavItemLink item={{ to: "/settings", label: "设置", icon: SettingsIcon }} />
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />

      <ListDialog open={listDialogOpen} onOpenChange={setListDialogOpen} />
      <TagDialog open={tagDialogOpen} onOpenChange={setTagDialogOpen} />
      <NameDialog
        open={folderDialogOpen}
        onOpenChange={setFolderDialogOpen}
        title="新建文件夹"
        placeholder="文件夹名称"
        onSubmit={(name) => createFolder.mutate({ name })}
      />
    </Sidebar>
  )
}
