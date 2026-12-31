import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CharactersPage from "@/app/characters/page";
import * as api from "@/lib/api";
import type { CharacterRead } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    listCharacters: vi.fn(),
    createCharacter: vi.fn(),
    deleteCharacter: vi.fn(),
  };
});

const mockedListCharacters = vi.mocked(api.listCharacters);
const mockedCreateCharacter = vi.mocked(api.createCharacter);
const mockedDeleteCharacter = vi.mocked(api.deleteCharacter);

function makeImageFile(name: string, type = "image/png"): File {
  return new File(["binary-image-data"], name, { type });
}

const sampleCharacter: CharacterRead = {
  id: "char-1",
  name: "Elena Vance",
  prompt_tokens: "young woman, silver bob haircut, cyberpunk trench coat",
  face_weight: 0.85,
  reference_paths: [
    "characters/char-1/ref_0.png",
    "characters/char-1/ref_1.png",
  ],
  created_at: "2026-01-01T12:00:00Z",
};

describe("Character Bank (/characters)", () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    URL.createObjectURL = vi.fn((file: Blob) => `blob:preview-${(file as File).name ?? "file"}`);
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
  });

  it("renders gallery cards with mediaUrl thumbnails, prompt tokens, and face_weight badge", async () => {
    mockedListCharacters.mockResolvedValueOnce([sampleCharacter]);

    render(<CharactersPage />);

    await screen.findByText("Elena Vance");
    const gallery = screen.getByRole("region", { name: /character gallery/i });
    expect(within(gallery).getByText("Elena Vance")).toBeInTheDocument();
    expect(
      within(gallery).getByText(
        /young woman, silver bob haircut, cyberpunk trench coat/i
      )
    ).toBeInTheDocument();
    expect(within(gallery).getByText("Face 0.85")).toBeInTheDocument();

    const images = screen.getAllByRole("img", { name: /Elena Vance/i });
    expect(images).toHaveLength(2);
    expect(images[0]).toHaveAttribute(
      "src",
      api.mediaUrl("characters/char-1/ref_0.png")
    );
    expect(images[1]).toHaveAttribute(
      "src",
      api.mediaUrl("characters/char-1/ref_1.png")
    );
  });

  it("validates required name, prompt_tokens, and 1-5 reference images before submitting", async () => {
    mockedListCharacters.mockResolvedValueOnce([]);

    render(<CharactersPage />);
    await screen.findByText(/no characters yet/i);

    fireEvent.click(screen.getByRole("button", { name: /create character/i }));

    expect(await screen.findByText(/character name is required/i)).toBeInTheDocument();
    expect(screen.getByText(/prompt tokens are required/i)).toBeInTheDocument();
    expect(
      screen.getByText(/upload between 1 and 5 reference images/i)
    ).toBeInTheDocument();
    expect(mockedCreateCharacter).not.toHaveBeenCalled();

    // Test > 5 images validation
    fireEvent.change(screen.getByLabelText(/character name/i), {
      target: { value: "Marcus" },
    });
    fireEvent.change(screen.getByLabelText(/prompt tokens/i), {
      target: { value: "scarred detective, leather jacket" },
    });

    const fileInput = screen.getByLabelText(/reference images/i);
    const sixFiles = Array.from({ length: 6 }, (_, i) =>
      makeImageFile(`ref-${i}.png`)
    );
    fireEvent.change(fileInput, { target: { files: sixFiles } });

    fireEvent.click(screen.getByRole("button", { name: /create character/i }));

    expect(
      await screen.findByText(/at most 5 reference images/i)
    ).toBeInTheDocument();
    expect(mockedCreateCharacter).not.toHaveBeenCalled();
  });

  it("submits character creation with local preview, slider weight, and disables during submit", async () => {
    mockedListCharacters.mockResolvedValueOnce([]);

    let resolveCreate!: (value: CharacterRead) => void;
    mockedCreateCharacter.mockImplementationOnce(
      () =>
        new Promise<CharacterRead>((resolve) => {
          resolveCreate = resolve;
        })
    );

    render(<CharactersPage />);
    await screen.findByText(/no characters yet/i);

    fireEvent.change(screen.getByLabelText(/character name/i), {
      target: { value: "Kaelen" },
    });
    fireEvent.change(screen.getByLabelText(/prompt tokens/i), {
      target: { value: "tall courier, neon visor, dark parka" },
    });
    fireEvent.change(screen.getByLabelText(/face weight/i), {
      target: { value: "1.15" },
    });

    const files = [makeImageFile("kaelen-1.png"), makeImageFile("kaelen-2.webp", "image/webp")];
    fireEvent.change(screen.getByLabelText(/reference images/i), {
      target: { files },
    });

    expect(screen.getByAltText(/preview kaelen-1\.png/i)).toHaveAttribute(
      "src",
      "blob:preview-kaelen-1.png"
    );

    const submitButton = screen.getByRole("button", { name: /create character/i });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(submitButton).toBeDisabled();
    });

    expect(mockedCreateCharacter).toHaveBeenCalledWith({
      name: "Kaelen",
      prompt_tokens: "tall courier, neon visor, dark parka",
      face_weight: 1.15,
      files,
    });

    resolveCreate({
      id: "char-2",
      name: "Kaelen",
      prompt_tokens: "tall courier, neon visor, dark parka",
      face_weight: 1.15,
      reference_paths: ["characters/char-2/ref_0.png"],
      created_at: "2026-01-01T12:05:00Z",
    });

    expect(await screen.findByText("Kaelen")).toBeInTheDocument();
    expect(submitButton).not.toBeDisabled();
  });

  it("deletes a character when its Delete button is clicked", async () => {
    mockedListCharacters.mockResolvedValueOnce([sampleCharacter]);
    mockedDeleteCharacter.mockResolvedValueOnce(undefined);

    render(<CharactersPage />);
    expect(await screen.findByText("Elena Vance")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /delete character elena vance/i })
    );

    await waitFor(() => {
      expect(mockedDeleteCharacter).toHaveBeenCalledWith("char-1");
      expect(screen.queryByText("Elena Vance")).not.toBeInTheDocument();
    });
  });

  it("shows inline error alert when API submission fails", async () => {
    mockedListCharacters.mockResolvedValueOnce([]);
    mockedCreateCharacter.mockRejectedValueOnce(new Error("Invalid image upload"));

    render(<CharactersPage />);
    await screen.findByText(/no characters yet/i);

    fireEvent.change(screen.getByLabelText(/character name/i), {
      target: { value: "Nova" },
    });
    fireEvent.change(screen.getByLabelText(/prompt tokens/i), {
      target: { value: "pilot helmet, flight suit" },
    });
    fireEvent.change(screen.getByLabelText(/reference images/i), {
      target: { files: [makeImageFile("nova.png")] },
    });

    fireEvent.click(screen.getByRole("button", { name: /create character/i }));

    expect(await screen.findByText(/invalid image upload/i)).toBeInTheDocument();
  });
});
