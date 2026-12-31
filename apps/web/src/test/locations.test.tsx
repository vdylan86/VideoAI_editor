import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LocationsPage from "@/app/locations/page";
import * as api from "@/lib/api";
import type { LocationRead } from "@/lib/types";
import { changeInput, makeImageFile, setupMockObjectUrls } from "./testHelpers";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  listLocations: vi.fn(), createLocation: vi.fn(), deleteLocation: vi.fn(),
}));

const sampleLocation: LocationRead = {
  id: "loc-1", name: "Rainy Neon Alley", prompt_tokens: "wet cobblestone alley, holographic signs, steam vents",
  scene_weight: 0.65, anchor_image_path: "locations/loc-1/anchor.png", created_at: "2026-01-01T12:00:00Z",
};

describe("Location Anchor (/locations)", () => {
  let restoreUrls: () => void;
  beforeEach(() => { vi.clearAllMocks(); restoreUrls = setupMockObjectUrls(); });
  afterEach(() => restoreUrls());

  it("renders gallery cards with mediaUrl anchor image, prompt tokens, and scene_weight badge", async () => {
    vi.mocked(api.listLocations).mockResolvedValueOnce([sampleLocation]);
    render(<LocationsPage />);

    await screen.findByText("Rainy Neon Alley");
    const gallery = screen.getByRole("region", { name: /location gallery/i });
    expect(within(gallery).getByText("Rainy Neon Alley")).toBeInTheDocument();
    expect(within(gallery).getByText(/wet cobblestone alley, holographic signs, steam vents/i)).toBeInTheDocument();
    expect(within(gallery).getByText("Scene 0.65")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Rainy Neon Alley/i })).toHaveAttribute("src", api.mediaUrl("locations/loc-1/anchor.png"));
  });

  it("validates required name, prompt_tokens, and single anchor image before submitting", async () => {
    vi.mocked(api.listLocations).mockResolvedValueOnce([]);
    render(<LocationsPage />);
    await screen.findByText(/no locations yet/i);

    fireEvent.click(screen.getByRole("button", { name: /create location/i }));
    expect(await screen.findByText(/location name is required/i)).toBeInTheDocument();
    expect(screen.getByText(/prompt tokens are required/i)).toBeInTheDocument();
    expect(screen.getByText(/anchor image is required/i)).toBeInTheDocument();
    expect(api.createLocation).not.toHaveBeenCalled();
  });

  it("submits location creation with local preview, scene_weight slider, and loading state", async () => {
    vi.mocked(api.listLocations).mockResolvedValueOnce([]);
    let resolveCreate!: (value: LocationRead) => void;
    vi.mocked(api.createLocation).mockImplementationOnce(() => new Promise((r) => { resolveCreate = r; }));

    render(<LocationsPage />);
    await screen.findByText(/no locations yet/i);

    changeInput(/location name/i, "Orbital Greenhouse");
    changeInput(/prompt tokens/i, "glass geodesic dome, bioluminescent ferns, mist");
    changeInput(/scene weight/i, "0.9");
    const anchorFile = makeImageFile("greenhouse.jpg", "image/jpeg");
    fireEvent.change(screen.getByLabelText(/anchor image/i), { target: { files: [anchorFile] } });

    expect(screen.getByAltText(/preview greenhouse\.jpg/i)).toHaveAttribute("src", "blob:preview-greenhouse.jpg");

    const submitButton = screen.getByRole("button", { name: /create location/i });
    fireEvent.click(submitButton);
    await waitFor(() => expect(submitButton).toBeDisabled());
    expect(api.createLocation).toHaveBeenCalledWith({ name: "Orbital Greenhouse", prompt_tokens: "glass geodesic dome, bioluminescent ferns, mist", scene_weight: 0.9, file: anchorFile });

    resolveCreate({ id: "loc-2", name: "Orbital Greenhouse", prompt_tokens: "glass geodesic dome, bioluminescent ferns, mist", scene_weight: 0.9, anchor_image_path: "locations/loc-2/anchor.jpg", created_at: "2026-01-01T12:05:00Z" });
    expect(await screen.findByText("Orbital Greenhouse")).toBeInTheDocument();
    expect(submitButton).not.toBeDisabled();
  });

  it("deletes a location when its Delete button is clicked", async () => {
    vi.mocked(api.listLocations).mockResolvedValueOnce([sampleLocation]);
    vi.mocked(api.deleteLocation).mockResolvedValueOnce(undefined);
    render(<LocationsPage />);
    expect(await screen.findByText("Rainy Neon Alley")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /delete location rainy neon alley/i }));
    await waitFor(() => {
      expect(api.deleteLocation).toHaveBeenCalledWith("loc-1");
      expect(screen.queryByText("Rainy Neon Alley")).not.toBeInTheDocument();
    });
  });

  it("shows inline error alert when API submission fails", async () => {
    vi.mocked(api.listLocations).mockResolvedValueOnce([]);
    vi.mocked(api.createLocation).mockRejectedValueOnce(new Error("Upload too large"));

    render(<LocationsPage />);
    await screen.findByText(/no locations yet/i);
    changeInput(/location name/i, "Subway Platform");
    changeInput(/prompt tokens/i, "tiled underground station, fluorescent flicker");
    fireEvent.change(screen.getByLabelText(/anchor image/i), { target: { files: [makeImageFile("subway.png")] } });
    fireEvent.click(screen.getByRole("button", { name: /create location/i }));

    expect(await screen.findByText(/upload too large/i)).toBeInTheDocument();
  });
});
