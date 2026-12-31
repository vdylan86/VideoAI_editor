import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HealthStatusBanner } from "@/components/HealthStatusBanner";

describe("HealthStatusBanner", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  const mockHealth = (body: object) => {
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => body } as Response);
  };

  it("renders healthy dependency badges when all services are ok", async () => {
    mockHealth({ status: "ok", sqlite: true, comfyui: true, ffmpeg: true });
    render(<HealthStatusBanner pollIntervalMs={0} />);

    await waitFor(() => {
      for (const label of [/API/i, /SQLite/i, /ComfyUI/i, /FFmpeg/i]) {
        expect(screen.getByText(label)).toBeInTheDocument();
      }
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renders degraded warning banner when ComfyUI or FFmpeg is offline", async () => {
    mockHealth({ status: "degraded", sqlite: true, comfyui: false, ffmpeg: true });
    render(<HealthStatusBanner pollIntervalMs={0} />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/degraded|comfyui/i);
    });
  });

  it("renders offline warning banner when API is unreachable", async () => {
    globalThis.fetch = vi.fn().mockRejectedValue(new Error("ECONNREFUSED"));
    render(<HealthStatusBanner pollIntervalMs={0} />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/unreachable|offline/i);
    });
  });
});
