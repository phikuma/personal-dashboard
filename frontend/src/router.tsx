import { Navigate, createBrowserRouter } from "react-router"

import { AppLayout } from "@/components/layout/app-layout"
import { CalendarPage } from "@/pages/calendar-page"
import { ChatPage } from "@/pages/chat-page"
import { DrivePage } from "@/pages/drive-page"
import { FocusPage } from "@/pages/focus-page"
import { OverviewPage } from "@/pages/overview-page"
import { ReviewPage } from "@/pages/review-page"
import { TopicPage } from "@/pages/topic-page"
import { SettingsPage } from "@/pages/settings-page"
import {
  CompletedPage,
  DateViewPage,
  InboxPage,
  ListPage,
  TagPage,
  TrashPage,
} from "@/pages/task-page"
import { TaskRedirect } from "@/pages/task-redirect"

export const router = createBrowserRouter([
  {
    path: "/",
    element: <AppLayout />,
    children: [
      { index: true, element: <Navigate to="/today" replace /> },
      { path: "today", element: <DateViewPage key="today" view="today" /> },
      { path: "tomorrow", element: <DateViewPage key="tomorrow" view="tomorrow" /> },
      { path: "next7", element: <DateViewPage key="next7" view="next7" /> },
      { path: "inbox", element: <InboxPage /> },
      { path: "lists/:listId", element: <ListPage /> },
      { path: "tags/:tagId", element: <TagPage /> },
      { path: "completed", element: <CompletedPage /> },
      { path: "trash", element: <TrashPage /> },
      { path: "calendar", element: <CalendarPage /> },
      { path: "files", element: <Navigate to="/files/drive" replace /> },
      { path: "files/:root/*", element: <DrivePage /> },
      { path: "chat", element: <ChatPage /> },
      { path: "chat/:conversationId", element: <ChatPage /> },
      { path: "focus", element: <FocusPage /> },
      { path: "overview", element: <OverviewPage /> },
      { path: "topics/:topicId", element: <TopicPage /> },
      { path: "review", element: <ReviewPage /> },
      { path: "tasks/:taskId", element: <TaskRedirect /> },
      { path: "settings", element: <SettingsPage /> },
      { path: "*", element: <Navigate to="/today" replace /> },
    ],
  },
])
