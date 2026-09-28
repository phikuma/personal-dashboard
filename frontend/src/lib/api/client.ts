import createClient from "openapi-fetch"

import type { paths } from "./schema"

export const api = createClient<paths>({ baseUrl: "" })

export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : `请求失败（${status}）`)
    this.status = status
    this.detail = detail
  }
}

type FetchResult<T> = { data?: T; error?: unknown; response: Response }

/** Resolve an openapi-fetch call to its data, throwing ApiError on non-2xx. */
export async function unwrap<T>(call: Promise<FetchResult<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) {
    const detail = (error as { detail?: unknown } | undefined)?.detail ?? error
    throw new ApiError(response.status, detail)
  }
  return data as T
}
