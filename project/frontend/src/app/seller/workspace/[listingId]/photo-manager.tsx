"use client";

import Image from "next/image";
import { useRef, useState } from "react";
import type { ListingPhoto } from "@/server/property";
import { getListingPhotos, startPhotoUpload, verifyPhotoUpload } from "../actions";
import { putPhoto } from "./photo-transfer";

type Transfer = {
  key: string; action: string; file: File; photo?: string; progress: number;
  state: "uploading" | "verifying" | "verified" | "failed"; error?: string;
};

export function PhotoManager({ listing, initial, selected, onChange, disabled }: {
  listing: string; initial: ListingPhoto[]; selected: string[];
  onChange: (ids: string[]) => void; disabled: boolean;
}) {
  const [inventory, setInventory] = useState(initial);
  const [transfers, setTransfers] = useState<Transfer[]>([]);
  const [message, setMessage] = useState("");
  const active = useRef(new Set<string>());
  const verified = inventory.filter((photo) => photo.upload_status === "verified");
  const update = (key: string, patch: Partial<Transfer>) => setTransfers((items) => items.map((item) => item.key === key ? { ...item, ...patch } : item));
  async function refresh() {
    const result = await getListingPhotos(listing);
    if (!result.ok) throw new Error(result.message);
    setInventory((current) => [...new Map([...current, ...result.data].map((photo) => [photo.id, photo])).values()]);
    return result.data;
  }
  async function transfer(item: Transfer) {
    if (active.current.has(item.key)) return;
    active.current.add(item.key);
    update(item.key, { state: "uploading", progress: 0, error: undefined });
    try {
      if (!["image/jpeg", "image/png", "image/webp"].includes(item.file.type) || item.file.size < 1 || item.file.size > 10_485_760)
        throw new Error("Choose a JPEG, PNG or WebP image between 1 byte and 10 MiB.");
      if (item.photo) {
        const previous = await verifyPhotoUpload(listing, item.photo);
        if (previous.ok) {
          await refresh();
          update(item.key, { state: "verified", progress: 100 });
          return;
        }
        const rows = await refresh();
        if (rows.find((photo) => photo.id === item.photo)?.upload_status === "rejected") {
          item = { ...item, action: crypto.randomUUID(), photo: undefined };
          update(item.key, { action: item.action, photo: undefined });
        }
      }
      const initiated = await startPhotoUpload(listing, { upload_action_id: item.action,
        filename: item.file.name, content_type: item.file.type, size_bytes: item.file.size });
      if (!initiated.ok) throw new Error(initiated.message);
      const upload = initiated.data;
      update(item.key, { photo: upload.photo.id });
      await putPhoto(upload.upload_url, upload.required_headers, item.file, (progress) => update(item.key, { progress }));
      update(item.key, { state: "verifying", progress: 100 });
      const result = await verifyPhotoUpload(listing, upload.photo.id);
      if (!result.ok) throw new Error(result.message);
      await refresh();
      update(item.key, { state: "verified" });
    } catch (error) {
      update(item.key, { state: "failed", error: error instanceof Error ? error.message : "Photo upload failed. Retry this file." });
    } finally {
      active.current.delete(item.key);
    }
  }
  function move(index: number, change: number) {
    const ids = [...selected];
    [ids[index], ids[index + change]] = [ids[index + change], ids[index]];
    onChange(ids);
  }
  return <fieldset className="photo-manager" disabled={disabled}>
    <legend>Draft photos</legend>
    <p>Upload JPEG, PNG or WebP images up to 10 MiB each. Include up to 20 verified photos, arrange them, then Save draft.</p>
    <label>Upload photos<input type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={(event) => {
      const items = Array.from(event.target.files ?? []).map((file): Transfer => ({
        key: crypto.randomUUID(), action: crypto.randomUUID(), file, progress: 0, state: "uploading" }));
      setTransfers((current) => [...current, ...items]);
      for (const item of items) void transfer(item);
      event.target.value = "";
    }} /></label>
    <ul className="photo-transfers" aria-live="polite">{transfers.map((item) => <li key={item.key} data-testid="upload-row" data-filename={item.file.name}>
      <strong>{item.file.name}</strong><span>{item.state === "uploading" ? `Uploading ${item.progress}%` : item.state === "verifying" ? "Verifying image" : item.state === "verified" ? "Verified — ready to include" : "Failed"}</span>
      {item.state === "uploading" && <progress max={100} value={item.progress} aria-label={`Upload progress for ${item.file.name}`} />}
      {item.error && <p role="alert">{item.error}</p>}
      {item.state === "failed" && <button className="button" type="button" onClick={() => void transfer(item)}>Retry {item.file.name}</button>}
    </li>)}</ul>
    <button className="button" type="button" onClick={() => void refresh().then(() => setMessage("Photo inventory refreshed.")).catch((error: Error) => setMessage(error.message))}>Refresh photo inventory</button>
    {message && <p role="status">{message}</p>}
    <div className="photo-options">{verified.map((photo, index) => <div className="photo-option" key={photo.id}>
      {photo.url && <Image src={photo.url} alt={`Verified photo ${index + 1}`} width={320} height={240} unoptimized />}
      <label className="checkbox-label"><input type="checkbox" checked={selected.includes(photo.id)} disabled={!selected.includes(photo.id) && selected.length >= 20}
        onChange={(event) => onChange(event.target.checked ? [...selected, photo.id] : selected.filter((id) => id !== photo.id))} />Include photo {index + 1} in draft</label>
    </div>)}</div>
    {inventory.filter((photo) => photo.upload_status !== "verified").map((photo) => <p key={photo.id}>Upload {photo.id.slice(0, 8)}: {photo.upload_status}. {photo.upload_status === "rejected" ? "Select a valid file to upload again." : "Use Retry while the file is selected, or select it again."}</p>)}
    <ol className="photo-order">{selected.map((id, index) => <li key={id}>
      <span>Draft photo {index + 1}{index === 0 ? " · first in draft" : ""}</span>
      <button className="button" type="button" aria-label={`Move draft photo ${index + 1} earlier`} disabled={index === 0} onClick={() => move(index, -1)}>Earlier</button>
      <button className="button" type="button" aria-label={`Move draft photo ${index + 1} later`} disabled={index === selected.length - 1} onClick={() => move(index, 1)}>Later</button>
    </li>)}</ol>
  </fieldset>;
}
