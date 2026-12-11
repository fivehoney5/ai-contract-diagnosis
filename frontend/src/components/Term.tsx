import { useId, useState, type ReactNode } from 'react'
import { GLOSSARY, type GlossaryTerm } from '../utils/glossary'

interface TermProps {
  /** glossary.ts의 키 */
  term: GlossaryTerm
  /** 화면에 보일 글자. 없으면 term을 그대로 보인다 (예: term="전세가율" children="전세가율 (보증금 ÷ 시세)") */
  children?: ReactNode
}

/**
 * 어려운 용어 옆에 탭하면 열리는 한 줄 풀이.
 * 마우스 툴팁은 휴대폰에서 안 보여서 버튼으로 연다. 용어마다 화면에서 처음 나오는 한 곳에만 쓴다.
 */
export function Term({ term, children }: TermProps) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return (
    <span className="term">
      <span className="term__word">{children ?? term}</span>
      <button
        type="button"
        className="term__toggle"
        aria-expanded={open}
        aria-controls={id}
        aria-label={`${term} 뜻 ${open ? '닫기' : '보기'}`}
        onClick={() => setOpen((v) => !v)}
      >
        ?
      </button>
      {open && (
        <span id={id} role="note" className="term__note">
          {GLOSSARY[term].short}
        </span>
      )}
    </span>
  )
}
