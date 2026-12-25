import { QueryClient } from "@tanstack/react-query";

/**
 * Cấu hình TanStack Query dùng chung cho cả ứng dụng.
 *
 * `networkMode: "always"` cho mutation: mặc định thư viện giữ lệnh gửi lại chờ
 * có mạng mà không báo gì. Người bệnh đã thấy "Đang gửi…" mãi khi mất mạng, và
 * điều dưỡng sẽ tưởng quyết định đang được lưu. Mất mạng thì phải báo lỗi ngay,
 * người dùng tự bấm gửi lại.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 5 * 60 * 1000, // 5 phút default
        gcTime: 15 * 60 * 1000,
        refetchOnWindowFocus: false,
        retry: 1,
      },
      mutations: { networkMode: "always" },
    },
  });
}
