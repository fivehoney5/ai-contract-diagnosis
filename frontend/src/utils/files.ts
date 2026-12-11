// 서버가 받는 문서 형식 (backend/app/api/routes/analyses.py DOCUMENT_TYPES)
export const ACCEPTED_TYPES = ['application/pdf', 'image/jpeg', 'image/png', 'image/webp']
export const ACCEPT_ATTR = '.pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp'

// 일부 브라우저에서는 PDF의 MIME 타입이 비어 있거나 다른 값으로 전달된다.
// 확장자와 PDF 헤더가 모두 맞을 때만 서버에 전송할 타입을 보정한다.
async function normalizePdf(file: File): Promise<File> {
  if (file.type === 'application/pdf' || !/\.pdf$/i.test(file.name)) return file

  let header: string
  try {
    header = await file.slice(0, 5).text()
  } catch {
    throw new Error(`${file.name} 파일을 읽을 수 없어요. 다시 선택해 주세요.`)
  }
  if (header !== '%PDF-') return file
  return new File([file], file.name, { type: 'application/pdf', lastModified: file.lastModified })
}

export async function prepareFiles(label: string, files: File[]): Promise<File[]> {
  const heic = files.find((f) => /\.hei[cf]$/i.test(f.name) || f.type === 'image/heic' || f.type === 'image/heif')
  if (heic) throw new Error(`${label}: 아이폰 HEIC 사진은 읽지 못해요. JPG로 바꿔서 올려 주세요.`)

  const prepared = await Promise.all(files.map(normalizePdf))
  const bad = prepared.find((f) => !ACCEPTED_TYPES.includes(f.type))
  if (bad) throw new Error(`${label}: ${bad.name}은(는) 받지 않는 형식이에요. PDF, JPG, PNG, WEBP만 올려 주세요.`)
  return prepared
}
