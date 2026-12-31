"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Users } from "lucide-react";
import {
  createCharacter,
  deleteCharacter,
  listCharacters,
} from "@/lib/api";
import type { CharacterCreateInput, CharacterRead } from "@/lib/types";
import { CharacterCard } from "./CharacterCard";
import { CharacterForm } from "./CharacterForm";

/** Character Bank page container for creating, browsing, and deleting character anchors. */
export function CharacterBank() {
  const [characters, setCharacters] = useState<CharacterRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadCharacters = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listCharacters();
      setCharacters(data);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load characters."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCharacters();
  }, [loadCharacters]);

  const handleCreate = async (input: CharacterCreateInput) => {
    const created = await createCharacter(input);
    setCharacters((prev) => [created, ...prev]);
  };

  const handleDelete = async (characterId: string) => {
    setDeletingId(characterId);
    setError(null);
    try {
      await deleteCharacter(characterId);
      setCharacters((prev) => prev.filter((item) => item.id !== characterId));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to delete character."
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
            Character Bank
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Upload reference portraits and prompt tokens to preserve character
            identity across shots.
          </p>
        </div>

        <span className="rounded-full border border-slate-800 bg-obsidian-900 px-3 py-1 text-xs font-medium text-slate-300">
          {characters.length} character{characters.length === 1 ? "" : "s"}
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
            onClick={() => void loadCharacters()}
            className="rounded-md border border-rose-500/40 px-2.5 py-1 text-xs font-medium hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      )}

      <div className="grid items-start gap-6 lg:grid-cols-[380px_1fr]">
        <CharacterForm onSubmit={handleCreate} />

        <section aria-label="Character gallery">
          {loading ? (
            <div className="grid gap-4 sm:grid-cols-2">
              {[1, 2, 3, 4].map((item) => (
                <div
                  key={item}
                  className="h-64 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900/70 p-4"
                />
              ))}
            </div>
          ) : characters.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-obsidian-900/50 px-6 py-16 text-center">
              <Users className="mx-auto h-10 w-10 text-slate-600" />
              <h2 className="mt-4 text-base font-semibold text-slate-200">
                No characters yet
              </h2>
              <p className="mx-auto mt-1 max-w-md text-sm text-slate-400">
                Add a character with 1 to 5 reference images on the left to bind
                consistent faces into your storyboard shots.
              </p>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              {characters.map((character) => (
                <CharacterCard
                  key={character.id}
                  character={character}
                  deleting={deletingId === character.id}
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
