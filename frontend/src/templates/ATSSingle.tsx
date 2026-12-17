import type { CSSProperties, ReactNode } from "react";

import type { ResumeData } from "../types/resume";
import {
  FONT_STACK,
  PRINT_CSS,
  basicsOf,
  contactParts,
  dateRange,
  readEntries,
  readList,
  readString,
} from "./shared";

const pageStyle: CSSProperties = {
  width: "210mm",
  minHeight: "297mm",
  boxSizing: "border-box",
  padding: "16mm 16mm",
  background: "#ffffff",
  color: "#1f2937",
  fontFamily: FONT_STACK,
  fontSize: "12.5px",
  lineHeight: 1.6,
};

const headerStyle: CSSProperties = {
  borderBottom: "2px solid #111827",
  paddingBottom: "10px",
  marginBottom: "14px",
};

const nameStyle: CSSProperties = {
  margin: 0,
  fontSize: "26px",
  fontWeight: 700,
  letterSpacing: "0.5px",
  color: "#111827",
};

const headlineStyle: CSSProperties = {
  margin: "4px 0 0",
  fontSize: "13px",
  color: "#374151",
};

const contactStyle: CSSProperties = {
  margin: "6px 0 0",
  fontSize: "11.5px",
  color: "#4b5563",
};

const sectionStyle: CSSProperties = { marginTop: "14px" };

const sectionTitleStyle: CSSProperties = {
  margin: 0,
  paddingBottom: "3px",
  borderBottom: "1px solid #d1d5db",
  fontSize: "12px",
  fontWeight: 700,
  letterSpacing: "1px",
  textTransform: "uppercase",
  color: "#111827",
};

const sectionBodyStyle: CSSProperties = { marginTop: "8px" };

const entryStyle: CSSProperties = { marginBottom: "10px" };

const entryHeaderStyle: CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "baseline",
  gap: "12px",
};

const entryTitleStyle: CSSProperties = {
  fontSize: "12.5px",
  fontWeight: 600,
  color: "#111827",
};

const entrySubtitleStyle: CSSProperties = {
  marginLeft: "6px",
  fontSize: "12px",
  color: "#4b5563",
};

const periodStyle: CSSProperties = {
  fontSize: "11px",
  color: "#6b7280",
  whiteSpace: "nowrap",
};

const paragraphStyle: CSSProperties = {
  margin: "3px 0 0",
  color: "#374151",
};

const bulletListStyle: CSSProperties = {
  margin: "4px 0 0",
  paddingLeft: "18px",
  color: "#374151",
};

const inlineLineStyle: CSSProperties = {
  margin: "0 0 4px",
  color: "#374151",
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="resume-section" style={sectionStyle}>
      <h2 style={sectionTitleStyle}>{title}</h2>
      <div style={sectionBodyStyle}>{children}</div>
    </section>
  );
}

function Bullets({ items }: { items: string[] }) {
  if (items.length === 0) {
    return null;
  }
  return (
    <ul style={bulletListStyle}>
      {items.map((item, index) => (
        <li key={index} style={{ margin: "1px 0" }}>
          {item}
        </li>
      ))}
    </ul>
  );
}

/**
 * Single-column, ATS-safe resume. No tables, columns or images: headings and
 * plain lists only, so text extractors read it top to bottom.
 */
export function ATSSingle({ data }: { data: ResumeData }) {
  const basics = basicsOf(data);
  const name = readString(basics, "name") || "你的姓名";
  const headline = readString(basics, "headline");
  const contacts = contactParts(basics);

  const summary = readString(data, "summary");
  const work = readEntries(data.work);
  const education = readEntries(data.education);
  const projects = readEntries(data.projects);
  const skills = readEntries(data.skills);
  const awards = readEntries(data.awards);
  const languages = readEntries(data.languages);

  return (
    <article className="resume-doc resume-doc--ats" style={pageStyle}>
      <style>{PRINT_CSS}</style>

      <header style={headerStyle}>
        <h1 style={nameStyle}>{name}</h1>
        {headline ? <p style={headlineStyle}>{headline}</p> : null}
        {contacts.length > 0 ? (
          <p style={contactStyle}>{contacts.join("  ·  ")}</p>
        ) : null}
      </header>

      {summary ? (
        <Section title="个人简介">
          <p style={paragraphStyle}>{summary}</p>
        </Section>
      ) : null}

      {work.length > 0 ? (
        <Section title="工作经历">
          {work.map((item, index) => {
            const company = readString(item, "name");
            const position = readString(item, "position");
            const period = dateRange(
              readString(item, "startDate"),
              readString(item, "endDate"),
            );
            const detail = readString(item, "summary");
            return (
              <div className="resume-entry" key={index} style={entryStyle}>
                <div style={entryHeaderStyle}>
                  <div>
                    <span style={entryTitleStyle}>
                      {position || company || "工作经历"}
                    </span>
                    {position && company ? (
                      <span style={entrySubtitleStyle}>{company}</span>
                    ) : null}
                  </div>
                  {period ? <span style={periodStyle}>{period}</span> : null}
                </div>
                {detail ? <p style={paragraphStyle}>{detail}</p> : null}
                <Bullets items={readList(item, "highlights")} />
              </div>
            );
          })}
        </Section>
      ) : null}

      {education.length > 0 ? (
        <Section title="教育经历">
          {education.map((item, index) => {
            const institution = readString(item, "institution");
            const area = readString(item, "area");
            const studyType = readString(item, "studyType");
            const period = dateRange(
              readString(item, "startDate"),
              readString(item, "endDate"),
            );
            const subtitle = [studyType, area].filter(Boolean).join(" · ");
            return (
              <div className="resume-entry" key={index} style={entryStyle}>
                <div style={entryHeaderStyle}>
                  <div>
                    <span style={entryTitleStyle}>
                      {institution || studyType || "教育经历"}
                    </span>
                    {institution && subtitle ? (
                      <span style={entrySubtitleStyle}>{subtitle}</span>
                    ) : null}
                  </div>
                  {period ? <span style={periodStyle}>{period}</span> : null}
                </div>
              </div>
            );
          })}
        </Section>
      ) : null}

      {projects.length > 0 ? (
        <Section title="项目经历">
          {projects.map((item, index) => {
            const projectName = readString(item, "name");
            const description = readString(item, "description");
            return (
              <div className="resume-entry" key={index} style={entryStyle}>
                <span style={entryTitleStyle}>{projectName || "项目经历"}</span>
                {description ? (
                  <p style={paragraphStyle}>{description}</p>
                ) : null}
                <Bullets items={readList(item, "highlights")} />
              </div>
            );
          })}
        </Section>
      ) : null}

      {skills.length > 0 ? (
        <Section title="技能">
          {skills.map((item, index) => {
            const skill = readString(item, "name");
            const level = readString(item, "level");
            const keywords = readList(item, "keywords");
            return (
              <p key={index} style={inlineLineStyle}>
                {skill ? (
                  <span style={entryTitleStyle}>{skill}</span>
                ) : null}
                {level ? <span style={entrySubtitleStyle}>{level}</span> : null}
                {keywords.length > 0 ? (
                  <span style={entrySubtitleStyle}>
                    {keywords.join("、")}
                  </span>
                ) : null}
              </p>
            );
          })}
        </Section>
      ) : null}

      {awards.length > 0 ? (
        <Section title="荣誉奖项">
          {awards.map((item, index) => {
            const title = readString(item, "title");
            const awarder = readString(item, "awarder");
            const date = readString(item, "date");
            const summaryText = readString(item, "summary");
            return (
              <div className="resume-entry" key={index} style={entryStyle}>
                <div style={entryHeaderStyle}>
                  <div>
                    <span style={entryTitleStyle}>{title || "荣誉奖项"}</span>
                    {awarder ? (
                      <span style={entrySubtitleStyle}>{awarder}</span>
                    ) : null}
                  </div>
                  {date ? <span style={periodStyle}>{date}</span> : null}
                </div>
                {summaryText ? (
                  <p style={paragraphStyle}>{summaryText}</p>
                ) : null}
              </div>
            );
          })}
        </Section>
      ) : null}

      {languages.length > 0 ? (
        <Section title="语言能力">
          {languages.map((item, index) => {
            const language = readString(item, "language");
            const fluency = readString(item, "fluency");
            return (
              <p key={index} style={inlineLineStyle}>
                <span style={entryTitleStyle}>{language || "语言"}</span>
                {fluency ? (
                  <span style={entrySubtitleStyle}>{fluency}</span>
                ) : null}
              </p>
            );
          })}
        </Section>
      ) : null}
    </article>
  );
}

export default ATSSingle;
