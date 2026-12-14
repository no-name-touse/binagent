export interface User {
  id: string;
  email: string;
  nickname: string;
  has_password: boolean;
  created_at: string;
  updated_at: string;
  last_login_at: string;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public retryAfter = 0,
  ) {
    super(message);
  }
}

export async function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers:
        body === undefined || body instanceof FormData
          ? undefined
          : { "Content-Type": "application/json" },
      body:
        body === undefined
          ? undefined
          : body instanceof FormData
            ? body
            : JSON.stringify(body),
      signal: AbortSignal.timeout(body instanceof FormData ? 60_000 : 20_000),
    });
  } catch {
    throw new ApiError("网络连接失败，请检查连接后重试", 0);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : response.status === 422
          ? "请检查输入内容后重试"
          : "服务暂时不可用，请稍后重试";
    throw new ApiError(
      message,
      response.status,
      Number(response.headers.get("Retry-After")) || 0,
    );
  }
  if (data === null)
    throw new ApiError("服务响应异常，请稍后重试", response.status);
  return data as T;
}
