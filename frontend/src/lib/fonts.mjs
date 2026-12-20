// The browser and offline renderer install the same weights before canvas measures text.
// Keep this function self-contained so Playwright can send it to an offline page.
export async function loadFonts(files) {
  await Promise.all(
    files.map(async ({ family, weight, variable, file, data, format = "woff2" }) => {
      const url = data
        ? "data:font/" + format + ";base64," + data
        : file
          ? "/fonts/" + file
          : "/api/fonts/" + family;
      const face = new FontFace(family, 'url("' + url + '")', {
        weight: variable || String(weight),
        // Keep the Tamil and Latin subsets of a family available together,
        // independent of which request finishes first.
        ...(file && /-tamil-\d+-normal/.test(file)
          ? { unicodeRange: "U+0964-0965,U+0B80-0BFF,U+200C-200D,U+20B9,U+25CC" }
          : {}),
        ...(file && /-latin-\d+-normal/.test(file) ? { unicodeRange: "U+0000-0B7F,U+0C00-10FFFF" } : {}),
      });
      document.fonts.add(await face.load());
    }),
  );
}
