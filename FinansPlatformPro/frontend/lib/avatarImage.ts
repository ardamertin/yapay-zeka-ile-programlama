// Profil fotoğrafı: dosya tarayıcıda 256x256'ya kırpılıp WebP/JPEG olarak yeniden kodlanır; sunucu ayrıca doğrular
// ve yeniden kodlar. Saf yardımcılar Node testlerinde, canvas kodu yalnızca tarayıcıda çalışır.

export const ACCEPTED_IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"] as const;
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const OUTPUT_SIDE = 256;
export const MAX_ENCODED_BYTES = 40 * 1024;
const QUALITIES = [0.85, 0.75, 0.65, 0.55, 0.45, 0.35];

export const UPLOAD_NOTE = "Yalnızca kendi görselini yükle; başkasına ait veya telifli görseller yüklememelisin.";

/** Seçilen dosyanın türü ve boyutu uygunsa null, değilse Türkçe hata iletisi. */
export function fileProblem(file: { type: string; size: number }): string | null {
  if (!(ACCEPTED_IMAGE_TYPES as readonly string[]).includes(file.type)) {
    return "Yalnızca JPEG, PNG veya WebP biçiminde bir fotoğraf seçebilirsiniz.";
  }
  if (file.size <= 0) return "Seçilen dosya boş görünüyor.";
  if (file.size > MAX_FILE_BYTES) return "Fotoğraf en fazla 10 MB olabilir.";
  return null;
}

/** Görselin ortasından en büyük kareyi seçer (kapak kırpma). */
export function coverCrop(width: number, height: number): { sx: number; sy: number; side: number } {
  const side = Math.max(1, Math.min(width, height));
  return { sx: Math.floor((width - side) / 2), sy: Math.floor((height - side) / 2), side };
}

/** data URI içindeki base64 verinin çözülmüş bayt uzunluğu. */
export function dataUriBytes(uri: string): number {
  const b64 = uri.slice(uri.indexOf(",") + 1);
  const padding = b64.endsWith("==") ? 2 : b64.endsWith("=") ? 1 : 0;
  return Math.floor((b64.length * 3) / 4) - padding;
}

/** Yalnızca sunucunun kabul ettiği türlerde, base64 kodlu bir görsel data URI'si mi? (SVG vb. asla) */
export function isSafeImageDataUri(uri: unknown): uri is string {
  return typeof uri === "string" && /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(uri);
}

/** Dosyayı tarayıcıda 256x256 kareye kırpar ve WebP (desteklenmiyorsa JPEG) olarak ~40 KB altına kodlar. */
export async function encodeAvatarFile(file: File): Promise<string> {
  const problem = fileProblem(file);
  if (problem) throw new Error(problem);
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    throw new Error("Fotoğraf okunamadı. Lütfen başka bir dosya deneyin.");
  }
  const canvas = document.createElement("canvas");
  canvas.width = OUTPUT_SIDE;
  canvas.height = OUTPUT_SIDE;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Tarayıcınız görsel işlemeyi desteklemiyor.");
  const { sx, sy, side } = coverCrop(bitmap.width, bitmap.height);
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(bitmap, sx, sy, side, side, 0, 0, OUTPUT_SIDE, OUTPUT_SIDE);
  bitmap.close();

  for (const type of ["image/webp", "image/jpeg"]) {
    for (const q of QUALITIES) {
      const uri = canvas.toDataURL(type, q);
      if (!uri.startsWith(`data:${type};`)) break; // bu tür desteklenmiyor (ör. eski Safari'de WebP)
      if (dataUriBytes(uri) <= MAX_ENCODED_BYTES) return uri;
    }
  }
  throw new Error("Fotoğraf yeterince küçültülemedi. Lütfen daha sade bir fotoğraf deneyin.");
}
