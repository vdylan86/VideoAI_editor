import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CharactersPage from "@/app/characters/page";
import * as api from "@/lib/api";
import type { CharacterRead } from "@/lib/types";
import { changeInput, makeImageFile, setupMockObjectUrls } from "./testHelpers";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  listCharacters: vi.fn(), createCharacter: vi.fn(), deleteCharacter: vi.fn(),
}));

const sampleCharacter: CharacterRead = {
  id: "char-1", name: "Elena Vance", prompt_tokens: "young woman, silver bob haircut, cyberpunk trench coat",
  face_weight: 0.85, reference_paths: ["characters/char-1/ref_0.png", "characters/char-1/ref_1.png"], created_at: "2026-01-01T12:00:00Z",
};

describe("Character Bank (/characters)", () => {
  let restoreUrls: () => void;
  beforeEach(() => { vi.clearAllMocks(); restoreUrls = setupMockObjectUrls(); });
  afterEach(() => restoreUrls());

  it("renders gallery cards with mediaUrl thumbnails, prompt tokens, and face_weight badge", async () => {
    vi.mocked(api.listCharacters).mockResolvedValueOnce([sampleCharacter]);
    render(<CharactersPage />);

    await screen.findByText("Elena Vance");
    const gallery = screen.getByRole("region", { name: /character gallery/i });
    expect(within(gallery).getByText("Elena Vance")).toBeInTheDocument();
    expect(within(gallery).getByText(/young woman, silver bob haircut, cyberpunk trench coat/i)).toBeInTheDocument();
    expect(within(gallery).getByText("Face 0.85")).toBeInTheDocument();

    const images = screen.getAllByRole("img", { name: /Elena Vance/i });
    expect(images).toHaveLength(2);
    expect(images[0]).toHaveAttribute("src", api.mediaUrl("characters/char-1/ref_0.png"));
    expect(images[1]).toHaveAttribute("src", api.mediaUrl("characters/char-1/ref_1.png"));
  });

  it("validates required name, prompt_tokens, and 1-5 reference images before submitting", async () => {
    vi.mocked(api.listCharacters).mockResolvedValueOnce([]);
    render(<CharactersPage />);
    await screen.findByText(/no characters yet/i);

    fireEvent.click(screen.getByRole("button", { name: /create character/i }));
    expect(await screen.findByText(/character name is required/i)).toBeInTheDocument();
    expect(screen.getByText(/prompt tokens are required/i)).toBeInTheDocument();
    expect(screen.getByText(/upload between 1 and 5 reference images/i)).toBeInTheDocument();
    expect(api.createCharacter).not.toHaveBeenCalled();

    changeInput(/character name/i, "Marcus");
    changeInput(/prompt tokens/i, "scarred detective, leather jacket");
    fireEvent.change(screen.getByLabelText(/reference images/i), { target: { files: Array.from({ length: 6 }, (_, i) => makeImageFile(`ref-${i}.png`)) } });
    fireEvent.click(screen.getByRole("button", { name: /create character/i }));

    expect(await screen.findByText(/at most 5 reference images/i)).toBeInTheDocument();
    expect(api.createCharacter).not.toHaveBeenCalled();
  });

  it("submits character creation with local preview, slider weight, and disables during submit", async () => {
    vi.mocked(api.listCharacters).mockResolvedValueOnce([]);
    let resolveCreate!: (value: CharacterRead) => void;
    vi.mocked(api.createCharacter).mockImplementationOnce(() => new Promise((r) => { resolveCreate = r; }));

    render(<CharactersPage />);
    await screen.findByText(/no characters yet/i);

    changeInput(/character name/i, "Kaelen");
    changeInput(/prompt tokens/i, "tall courier, neon visor, dark parka");
    changeInput(/face weight/i, "1.15");
    const files = [makeImageFile("kaelen-1.png"), makeImageFile("kaelen-2.webp", "image/webp")];
    fireEvent.change(screen.getByLabelText(/reference images/i), { target: { files } });

    expect(screen.getByAltText(/preview kaelen-1\.png/i)).toHaveAttribute("src", "blob:preview-kaelen-1.png");

    const submitButton = screen.getByRole("button", { name: /create character/i });
    fireEvent.click(submitButton);
    await waitFor(() => expect(submitButton).toBeDisabled());
    expect(api.createCharacter).toHaveBeenCalledWith({ name: "Kaelen", prompt_tokens: "tall courier, neon visor, dark parka", face_weight: 1.15, files });

    resolveCreate({ id: "char-2", name: "Kaelen", prompt_tokens: "tall courier, neon visor, dark parka", face_weight: 1.15, reference_paths: ["characters/char-2/ref_0.png"], created_at: "2026-01-01T12:05:00Z" });
    expect(await screen.findByText("Kaelen")).toBeInTheDocument();
    expect(submitButton).not.toBeDisabled();
  });

  it("deletes a character when its Delete button is clicked", async () => {
    vi.mocked(api.listCharacters).mockResolvedValueOnce([sampleCharacter]);
    vi.mocked(api.deleteCharacter).mockResolvedValueOnce(undefined);
    render(<CharactersPage />);
    expect(await screen.findByText("Elena Vance")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /delete character elena vance/i }));
    await waitFor(() => {
      expect(api.deleteCharacter).toHaveBeenCalledWith("char-1");
      expect(screen.queryByText("Elena Vance")).not.toBeInTheDocument();
    });
  });

  it("shows inline error alert when API submission fails", async () => {
    vi.mocked(api.listCharacters).mockResolvedValueOnce([]);
    vi.mocked(api.createCharacter).mockRejectedValueOnce(new Error("Invalid image upload"));

    render(<CharactersPage />);
    await screen.findByText(/no characters yet/i);
    changeInput(/character name/i, "Nova");
    changeInput(/prompt tokens/i, "pilot helmet, flight suit");
    fireEvent.change(screen.getByLabelText(/reference images/i), { target: { files: [makeImageFile("nova.png")] } });
    fireEvent.click(screen.getByRole("button", { name: /create character/i }));

    expect(await screen.findByText(/invalid image upload/i)).toBeInTheDocument();
  });
});
