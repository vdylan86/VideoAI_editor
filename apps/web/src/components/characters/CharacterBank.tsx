"use client";

import { Users } from "lucide-react";
import { createCharacter, deleteCharacter, listCharacters } from "@/lib/api";
import type { CharacterCreateInput, CharacterRead } from "@/lib/types";
import { AssetBank, type AssetBankConfig } from "@/components/assets/AssetBank";

const CHARACTER_CONFIG: AssetBankConfig<CharacterRead, CharacterCreateInput> = {
  entityLabel: "Character",
  entityLower: "character",
  pluralLower: "characters",
  pageTitle: "Character Bank",
  pageDescription: "Upload reference portraits and prompt tokens to preserve character identity across shots.",
  galleryLabel: "Character gallery",
  emptyTitle: "No characters yet",
  emptyDescription: "Add a character with 1 to 5 reference images on the left to bind consistent faces into your storyboard shots.",
  emptyIcon: Users,
  formAriaLabel: "Create character",
  formTitle: "New Character",
  formSubtitle: "Lock facial identity across storyboard keyframes",
  nameInputId: "character-name",
  nameLabel: "Character Name",
  namePlaceholder: "e.g. Elena Vance",
  tokensInputId: "character-prompt-tokens",
  tokensPlaceholder: "e.g. young woman, silver bob haircut, cyberpunk trench coat",
  weightInputId: "character-face-weight",
  weightLabel: "Face Weight",
  weightBadgePrefix: "Face",
  defaultWeight: 0.85,
  weightHints: ["0.00 (Subtle)", "0.85 (Default)", "2.00 (Strict)"],
  fileInputId: "character-images",
  fileLabel: "Reference Images (1–5)",
  multipleFiles: true,
  maxFiles: 5,
  dropzoneTitle: () => "Choose PNG, JPEG, or WebP portraits",
  dropzoneSubtitle: "Upload 1 to 5 clear angles for IP-Adapter face lock",
  missingFilesError: "Upload between 1 and 5 reference images.",
  submitLabel: "Create Character",
  getImages: (c) => c.reference_paths.map((path, idx) => ({ path, alt: `${c.name} reference ${idx + 1}` })),
  getWeight: (c) => c.face_weight,
  getFooterLabel: (c) => `${c.reference_paths.length} ref${c.reference_paths.length === 1 ? "" : "s"}`,
  listItems: listCharacters,
  buildInput: ({ name, prompt_tokens, weight, files }) => ({ name, prompt_tokens, face_weight: weight, files }),
  createItem: createCharacter,
  deleteItem: deleteCharacter,
};

export function CharacterBank() {
  return <AssetBank config={CHARACTER_CONFIG} />;
}
