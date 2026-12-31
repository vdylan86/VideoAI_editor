import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HealthStatusBanner } from "@/components/HealthStatusBanner";

describe("HealthStatusBanner", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("renders healthy dependency badges when all services are ok", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        status: "ok",
        sqlite: true,
        comfyui: true,
        ffmpeg: true,
      }),
    } as Response);

    render(<HealthStatusBanner pollIntervalMs={0} />);

    await waitFor(() => {
      expect(screen.getByText(/API/i)).toBeInTheDocument();
      expect(screen.getByText(/SQLite/i)).toBeInTheDocument();
      expect(screen.getByText(/ComfyUI/i)).toBeInTheDocument();
      expect(screen.getByText(/FFmpeg/i)).toBeInTheDocument();
    });

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renders degraded warning banner when ComfyUI or FFmpeg is offline", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        status: "degraded",
        sqlite: true,
        comfyui: false,
        ffmpeg: true,
      }),
    } as Response);

    render(<HealthStatusBanner pollIntervalMs={0} />);

    await waitFor(() => {
      const alert = screen.getByRole("alert");
      expect(alert).toBeInTheDocument();
      expect(alert).toHaveTextContent(/degraded|comfyui/i);
    });
  });

  it("renders offline warning banner when API is unreachable", async () => {
    globalThis.fetch = vi.fn().mockRejectedValue(new Error("ECONNREFUSED"));

    render(<HealthStatusBanner pollIntervalMs={0} />);

    await waitFor(() => {
      const alert = screen.getByRole("alert");
      expect(alert).toBeInTheDocument();
      expect(alert).toHaveTextContent(/unreachable|offline/i);
    });
  });
});
