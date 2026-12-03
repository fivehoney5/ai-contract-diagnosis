// 서버가 받는 문서 형식 (backend/app/api/routes/analyses.py DOCUMENT_TYPES)
export const ACCEPTED_TYPES = ['application/pdf', 'image/jpeg', 'image/png', 'image/webp']
export const ACCEPT_ATTR = '.pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp'

/** 서버가 받지 않는 파일이면 화면에 보여 줄 오류 문장, 괜찮으면 null */
export function checkFiles(label: string, files: File[]): string | null {
  const heic = files.find((f) => /\.hei[cf]$/i.test(f.name) || f.type === 'image/heic' || f.type === 'image/heif')
  if (heic) return `${label}: 아이폰 HEIC 사진은 읽지 못해요. JPG로 바꿔서 올려 주세요.`
  const bad = files.find((f) => !ACCEPTED_TYPES.includes(f.type))
  if (bad) return `${label}: ${bad.name}은(는) 받지 않는 형식이에요. PDF, JPG, PNG, WEBP만 올려 주세요.`
  return null
}
