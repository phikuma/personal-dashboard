import type { components, paths } from "./schema"

type Schemas = components["schemas"]

/** JSON body of an operation's 200 response, e.g. `ResponseOf<paths["/api/v1/x"]["get"]>`. */
export type ResponseOf<T> = T extends { responses: { 200: { content: { "application/json": infer R } } } } ? R : never
export type { paths }

export type Task = Schemas["TaskOut"]
export type TaskCreate = Schemas["TaskCreate"]
export type TaskUpdate = Schemas["TaskPatch"]
export type TaskMove = Schemas["TaskMove"]
export type ReminderInput = Schemas["ReminderInput"]

export type TaskList = Schemas["ListOut"]
export type ListCreate = Schemas["ListCreate"]
export type ListUpdate = Schemas["ListPatch"]
export type ListMove = Schemas["ListMove"]

export type Folder = Schemas["FolderOut"]
export type FolderCreate = Schemas["FolderCreate"]
export type FolderUpdate = Schemas["FolderPatch"]

export type Section = Schemas["SectionOut"]
export type SectionCreate = Schemas["FolderCreate"]
export type SectionUpdate = Schemas["FolderPatch"]

export type Tag = Schemas["TagOut"]
export type TagCreate = Schemas["TagCreate"]
export type TagUpdate = Schemas["TagPatch"]

export type Settings = Schemas["SettingsOut"]
export type SettingsUpdate = Schemas["SettingsPatch"]

export type MoveBody = Schemas["Move"]
