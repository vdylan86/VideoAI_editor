"use client";

import { MapPin } from "lucide-react";
import { createLocation, deleteLocation, listLocations } from "@/lib/api";
import type { LocationCreateInput, LocationRead } from "@/lib/types";
import { AssetBank, type AssetBankConfig } from "@/components/assets/AssetBank";

const LOCATION_CONFIG: AssetBankConfig<LocationRead, LocationCreateInput> = {
  entityLabel: "Location",
  entityLower: "location",
  pluralLower: "locations",
  pageTitle: "Location Anchors",
  pageDescription: "Save reference environments and scene prompt tokens to keep lighting and set design consistent across shots.",
  galleryLabel: "Location gallery",
  emptyTitle: "No locations yet",
  emptyDescription: "Upload an anchor image on the left to establish reusable set environments for your storyboard shots.",
  emptyIcon: MapPin,
  formAriaLabel: "Create location",
  formTitle: "New Location",
  formSubtitle: "Anchor environment lighting, layout, and atmosphere",
  nameInputId: "location-name",
  nameLabel: "Location Name",
  namePlaceholder: "e.g. Rainy Neon Alley",
  tokensInputId: "location-prompt-tokens",
  tokensPlaceholder: "e.g. wet cobblestone alley, holographic signs, steam vents",
  weightInputId: "location-scene-weight",
  weightLabel: "Scene Weight",
  weightBadgePrefix: "Scene",
  defaultWeight: 0.65,
  weightHints: ["0.00 (Loose)", "0.65 (Default)", "2.00 (Locked)"],
  fileInputId: "location-anchor-image",
  fileLabel: "Anchor Image",
  multipleFiles: false,
  maxFiles: 1,
  dropzoneTitle: (files) => files[0]?.name ?? "Choose PNG, JPEG, or WebP scene anchor",
  dropzoneSubtitle: "Single reference frame for environment conditioning",
  missingFilesError: "An anchor image is required.",
  submitLabel: "Create Location",
  getImages: (l) => [{ path: l.anchor_image_path, alt: `${l.name} anchor` }],
  getWeight: (l) => l.scene_weight,
  getFooterLabel: (l) => l.id.slice(0, 8),
  listItems: listLocations,
  buildInput: ({ name, prompt_tokens, weight, files }) => ({ name, prompt_tokens, scene_weight: weight, file: files[0] }),
  createItem: createLocation,
  deleteItem: deleteLocation,
};

export function LocationBank() {
  return <AssetBank config={LOCATION_CONFIG} />;
}
