"use client";

import Image from "next/image";
import type { Photo } from "@/components/listing-types";

export type GalleryEntry = { photo_id: string; caption?: string | null };
export type StoryEntry = { photo_id: string; title: string; body: string };

function reordered<T>(items: T[], index: number, change: number) {
  const next = [...items];
  [next[index], next[index + change]] = [next[index + change], next[index]];
  return next;
}

export function GalleryEditor({ photos, gallery, story, onGallery, onStory }: {
  photos: Photo[]; gallery: GalleryEntry[]; story: StoryEntry[];
  onGallery: (photos: GalleryEntry[]) => void; onStory: (photos: StoryEntry[]) => void;
}) {
  const byId = new Map(photos.map((photo) => [photo.photo_id, photo]));
  return <div className="gallery-editor">
    <h3>Showcase gallery</h3>
    <p>Choose saved draft photos. The first gallery photo is the cover. Featured stories must use gallery photos.</p>
    <div className="photo-options">{photos.map((photo, index) => <label key={photo.photo_id} className="checkbox-label">
      <input type="checkbox" checked={gallery.some((item) => item.photo_id === photo.photo_id)} onChange={(event) => {
        onGallery(event.target.checked ? [...gallery, { photo_id: photo.photo_id, caption: "" }] : gallery.filter((item) => item.photo_id !== photo.photo_id));
        if (!event.target.checked) onStory(story.filter((item) => item.photo_id !== photo.photo_id));
      }} />Use draft photo {index + 1} in gallery
    </label>)}</div>
    {gallery.map((item, index) => <div key={item.photo_id} className="gallery-edit-row" data-testid="gallery-edit-row">
      <h4>Gallery photo {index + 1}{index === 0 ? " · cover" : ""}</h4>
      {byId.get(item.photo_id)?.url && <Image src={byId.get(item.photo_id)!.url!} alt={`Gallery photo ${index + 1}`} width={320} height={240} unoptimized />}
      <label>Caption for gallery photo {index + 1}<input maxLength={500} value={item.caption ?? ""} onChange={(event) => onGallery(gallery.map((photo) => photo.photo_id === item.photo_id ? { ...photo, caption: event.target.value } : photo))} /></label>
      <div className="photo-row-actions">
        <button className="button" type="button" aria-label={`Move gallery photo ${index + 1} earlier`} disabled={index === 0} onClick={() => onGallery(reordered(gallery, index, -1))}>Earlier</button>
        <button className="button" type="button" aria-label={`Move gallery photo ${index + 1} later`} disabled={index === gallery.length - 1} onClick={() => onGallery(reordered(gallery, index, 1))}>Later</button>
      </div>
      <label className="checkbox-label"><input type="checkbox" checked={story.some((photo) => photo.photo_id === item.photo_id)} disabled={story.length >= 3 && !story.some((photo) => photo.photo_id === item.photo_id)} onChange={(event) => onStory(event.target.checked ? [...story, { photo_id: item.photo_id, title: "", body: "" }] : story.filter((photo) => photo.photo_id !== item.photo_id))} />Feature gallery photo {index + 1}</label>
    </div>)}
    <h3>Featured photo story ({story.length}/3)</h3>
    {story.map((item, index) => <div key={item.photo_id} className="gallery-edit-row">
      <h4>Featured photo {index + 1}</h4>
      <label>Story title {index + 1}<input required maxLength={160} value={item.title} onChange={(event) => onStory(story.map((photo) => photo.photo_id === item.photo_id ? { ...photo, title: event.target.value } : photo))} /></label>
      <label>Story text {index + 1}<textarea required maxLength={1000} rows={3} value={item.body} onChange={(event) => onStory(story.map((photo) => photo.photo_id === item.photo_id ? { ...photo, body: event.target.value } : photo))} /></label>
      <div className="photo-row-actions">
        <button className="button" type="button" aria-label={`Move featured photo ${index + 1} earlier`} disabled={index === 0} onClick={() => onStory(reordered(story, index, -1))}>Earlier</button>
        <button className="button" type="button" aria-label={`Move featured photo ${index + 1} later`} disabled={index === story.length - 1} onClick={() => onStory(reordered(story, index, 1))}>Later</button>
      </div>
    </div>)}
  </div>;
}
