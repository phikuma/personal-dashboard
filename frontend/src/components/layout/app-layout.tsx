import { Outlet } from "react-router"

import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import { AppSidebar } from "@/components/layout/app-sidebar"
import { FocusDocumentTitle } from "@/features/focus/focus-indicators"

export function AppLayout() {
  return (
    <SidebarProvider>
      <FocusDocumentTitle />
      <AppSidebar />
      <SidebarInset className="h-svh min-w-0 overflow-hidden">
        <Outlet />
      </SidebarInset>
    </SidebarProvider>
  )
}
