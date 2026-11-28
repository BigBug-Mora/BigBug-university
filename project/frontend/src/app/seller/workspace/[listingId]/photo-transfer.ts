/** Transfer bytes directly to the scoped S3 URL; retain no URLs in browser storage. */
export function putPhoto(url: string, headers: Record<string, string>, file: File, progress: (percent: number) => void) {
  return new Promise<void>((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", url);
    request.timeout = 120000;
    for (const [name, value] of Object.entries(headers)) request.setRequestHeader(name, value);
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) progress(Math.round(event.loaded / event.total * 100));
    };
    request.onload = () => {
      // A prior ambiguous PUT may already have created the immutable object.
      if ((request.status >= 200 && request.status < 300) || request.status === 412) resolve();
      else reject(new Error("Photo transfer failed. Retry this file."));
    };
    request.onerror = request.ontimeout = request.onabort = () => reject(new Error("Photo transfer interrupted. Retry this file."));
    request.send(file);
  });
}
