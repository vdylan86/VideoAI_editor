"use client";

import React, { useCallback, useEffect, useState } from "react";
import { MapPin } from "lucide-react";
import { createLocation, deleteLocation, listLocations } from "@/lib/api";
import type { LocationCreateInput, LocationRead } from "@/lib/types";
import { LocationCard } from "./LocationCard";
import { LocationForm } from "./LocationForm";

/** Location Anchor page container for creating, browsing, and deleting scene anchors. */
export function LocationBank() {
  const [locations, setLocations] = useState<LocationRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadLocations = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listLocations();
      setLocations(data);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load locations."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadLocations();
  }, [loadLocations]);

  const handleCreate = async (input: LocationCreateInput) => {
    const created = await createLocation(input);
    setLocations((prev) => [created, ...prev]);
  };

  const handleDelete = async (locationId: string) => {
    setDeletingId(locationId);
    setError(null);
    try {
      await deleteLocation(locationId);
      setLocations((prev) => prev.filter((item) => item.id !== locationId));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to delete location."
      );
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Location Anchors
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Save reference environments and scene prompt tokens to keep lighting
            and set design consistent across shots.
          </p>
        </div>

        <span className="rounded-full border border-slate-800 bg-obsidian-900 px-3 py-1 text-xs font-medium text-slate-300">
          {locations.length} location{locations.length === 1 ? "" : "s"}
        </span>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-center justify-between rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void loadLocations()}
            className="rounded-md border border-rose-500/40 px-2.5 py-1 text-xs font-medium hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      )}

      <div className="grid items-start gap-6 lg:grid-cols-[380px_1fr]">
        <LocationForm onSubmit={handleCreate} />

        <section aria-label="Location gallery">
          {loading ? (
            <div className="grid gap-4 sm:grid-cols-2">
              {[1, 2, 3, 4].map((item) => (
                <div
                  key={item}
                  className="h-64 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900/70 p-4"
                />
              ))}
            </div>
          ) : locations.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-obsidian-900/50 px-6 py-16 text-center">
              <MapPin className="mx-auto h-10 w-10 text-slate-600" />
              <h2 className="mt-4 text-base font-semibold text-slate-200">
                No locations yet
              </h2>
              <p className="mx-auto mt-1 max-w-md text-sm text-slate-400">
                Upload an anchor image on the left to establish reusable set
                environments for your storyboard shots.
              </p>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              {locations.map((location) => (
                <LocationCard
                  key={location.id}
                  location={location}
                  deleting={deletingId === location.id}
                  onDelete={(id) => void handleDelete(id)}
                />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
