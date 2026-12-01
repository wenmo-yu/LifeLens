"use client";

import { useState, type ReactNode } from "react";
import { desktopAvailable, openDesktopExternalLink } from "@/lib/desktop";

const inline = /\[([^\]\n]+)\]\(([^()\s]+)\)|\x60([^\x60\n]+)\x60|\*\*([^*\n]+)\*\*/g;
const fence = /^\s*(\x60{3,}|~{3,})([\w+-]*)\s*$/;
const heading = /^(#{1,6})\s+(.+)$/;
const bullet = /^\s*(?:[-*+]|\d+\.)\s+(.+)$/;

function safeHref(value: string): string | undefined {
  try {
    const url = new URL(value);
    if ((url.protocol === "https:" || url.protocol === "http:") &&
        !url.username && !url.password) return url.href;
  } catch {
    if (/^\/(?![\\/])[^\s\\]*$/.test(value)) return value;
  }
}

function MessageLink({ href, label }: { href: string; label: string }) {
  const [failed, setFailed] = useState(false);
  if (href.startsWith("/")) return <a href={href}>{label}</a>;
  return <><a href={href} target="_blank" rel="noopener noreferrer" onClick={(event) => {
    if (!desktopAvailable()) return;
    event.preventDefault();
    setFailed(false);
    void openDesktopExternalLink(href).catch(() => setFailed(true));
  }}>{label}</a>{failed && <small role="status"> 系统浏览器打开失败，请复制链接地址。</small>}</>;
}

function textParts(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  let from = 0;
  for (const match of text.matchAll(inline)) {
    const index = match.index ?? 0;
    parts.push(text.slice(from, index));
    const [, label, rawHref, code, emph] = match;
    const href = rawHref && safeHref(rawHref);
    if (href) parts.push(<MessageLink key={index} href={href} label={label} />);
    else if (code) parts.push(<code key={index}>{code}</code>);
    else if (emph) parts.push(<strong key={index}>{emph}</strong>);
    else parts.push(label || match[0]);
    from = index + match[0].length;
  }
  parts.push(text.slice(from));
  return parts;
}

const tableCells = (row: string) => row.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
const tableRule = (row: string) => row.includes("|") && tableCells(row).every((cell) => /^:?-{3,}:?$/.test(cell));

export function AgentMessageBody({ text }: { text: string }) {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  for (let index = 0; index < lines.length;) {
    const line = lines[index];
    const key = index++;
    if (!line.trim()) continue;
    const code = fence.exec(line);
    if (code) {
      const body: string[] = [];
      while (index < lines.length && !lines[index].trim().startsWith(code[1])) body.push(lines[index++]);
      if (index < lines.length) index++;
      blocks.push(<pre key={key} tabIndex={0}><code>{body.join("\n")}</code></pre>);
    } else if (line.includes("|") && index < lines.length && tableRule(lines[index])) {
      const headers = tableCells(line);
      const body: string[][] = [];
      index++;
      while (index < lines.length && lines[index].trim().includes("|")) body.push(tableCells(lines[index++]));
      blocks.push(<div className="agent-table-scroll" key={key}><table>
        <thead><tr>{headers.map((cell, column) => <th key={column} scope="col">{textParts(cell)}</th>)}</tr></thead>
        <tbody>{body.map((row, rowIndex) => <tr key={rowIndex}>
          {headers.map((_, column) => <td key={column}>{textParts(row[column] ?? "")}</td>)}
        </tr>)}</tbody>
      </table></div>);
    } else if (heading.test(line)) {
      blocks.push(<h4 key={key}>{textParts(heading.exec(line)![2])}</h4>);
    } else if (bullet.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const items = [bullet.exec(line)![1]];
      while (index < lines.length && bullet.test(lines[index]) && /^\s*\d+\./.test(lines[index]) === ordered) {
        items.push(bullet.exec(lines[index++])![1]);
      }
      const children = items.map((item, position) => <li key={position}>{textParts(item)}</li>);
      blocks.push(ordered ? <ol key={key}>{children}</ol> : <ul key={key}>{children}</ul>);
    } else {
      blocks.push(<p key={key}>{textParts(line)}</p>);
    }
  }
  return <div className="agent-markdown">{blocks}</div>;
}
