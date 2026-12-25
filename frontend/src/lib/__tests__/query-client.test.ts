import { MutationObserver, onlineManager } from "@tanstack/react-query";
import { afterEach, describe, expect, it } from "vitest";

import { createQueryClient } from "@/lib/query-client";

describe("query client", () => {
  afterEach(() => onlineManager.setOnline(true));

  it("mất mạng thì lệnh gửi báo lỗi ngay, không nằm chờ trong im lặng", async () => {
    onlineManager.setOnline(false);
    const send = new MutationObserver(createQueryClient(), {
      mutationFn: () => Promise.reject(new Error("Network Error")),
    });

    await expect(send.mutate()).rejects.toThrow("Network Error");
    expect(send.getCurrentResult().isPaused).toBe(false);
  });
});
