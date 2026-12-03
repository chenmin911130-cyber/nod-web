import type { ReactNode } from 'react'

export type Block =
  | { kind: 'h2'; text: string }
  | { kind: 'h3'; text: string }
  | { kind: 'p'; text: string }
  | { kind: 'ul'; items: string[] }

/** Parse the small markdown subset used by the checked-in legal/support copy. */
export function parseMarkdown(source: string, contactEmail: string): Block[] {
  const lines = source.split('{{CONTACT_EMAIL}}').join(contactEmail).split('\n')
  const blocks: Block[] = []
  let paragraph: string[] = []
  let items: string[] = []

  const flush = () => {
    if (paragraph.length > 0) {
      blocks.push({ kind: 'p', text: paragraph.join(' ') })
      paragraph = []
    }
    if (items.length > 0) {
      blocks.push({ kind: 'ul', items })
      items = []
    }
  }

  for (const raw of lines) {
    const line = raw.trim()
    if (line === '') {
      flush()
    } else if (line.startsWith('### ')) {
      flush()
      blocks.push({ kind: 'h3', text: line.slice(4) })
    } else if (line.startsWith('## ')) {
      flush()
      blocks.push({ kind: 'h2', text: line.slice(3) })
    } else if (line.startsWith('- ')) {
      if (paragraph.length > 0) flush()
      items.push(line.slice(2))
    } else if (line === '---') {
      flush()
    } else {
      if (items.length > 0) flush()
      paragraph.push(line)
    }
  }
  flush()
  return blocks
}

const INLINE = /(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g

function inline(text: string, key: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let last = 0
  let index = 0
  for (const match of text.matchAll(INLINE)) {
    const start = match.index ?? 0
    if (start > last) nodes.push(text.slice(last, start))
    const token = match[0]
    if (token.startsWith('**')) {
      nodes.push(<strong key={`${key}-b${index}`}>{token.slice(2, -2)}</strong>)
    } else {
      const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token)
      if (link) {
        nodes.push(
          <a key={`${key}-l${index}`} href={link[2]}>
            {link[1]}
          </a>,
        )
      } else {
        nodes.push(token)
      }
    }
    last = start + token.length
    index += 1
  }
  if (last < text.length) nodes.push(text.slice(last))
  return nodes
}

export default function Markdown({ source, contactEmail }: { source: string; contactEmail: string }) {
  const blocks = parseMarkdown(source, contactEmail)
  return (
    <>
      {blocks.map((block, i) => {
        const key = `b${i}`
        if (block.kind === 'h2') return <h2 key={key}>{inline(block.text, key)}</h2>
        if (block.kind === 'h3') return <h3 key={key}>{inline(block.text, key)}</h3>
        if (block.kind === 'ul') {
          return (
            <ul key={key}>
              {block.items.map((item, j) => (
                <li key={`${key}-i${j}`}>{inline(item, `${key}-i${j}`)}</li>
              ))}
            </ul>
          )
        }
        return <p key={key}>{inline(block.text, key)}</p>
      })}
    </>
  )
}
