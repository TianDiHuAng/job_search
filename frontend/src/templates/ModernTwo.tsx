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

const ACCENT = "#0f766e";

const pageStyle: CSSProperties = {
  width: "210mm",
  minHeight: "297mm",
  boxSizing: "border-box",
  display: "grid",
  gridTemplateColumns: "35% 65%",
  background: "#ffffff",
  color: "#1f2937",
  fontFamily: FONT_STACK,
  fontSize: "12px",
  lineHeight: 1.55,
};

const sidebarStyle: CSSProperties = {
  background: "#eef5f4",
  padding: "14mm 7mm",
  color: "#1f2937",
};

const mainStyle: CSSProperties = {
  padding: "14mm 10mm 14mm 9mm",
};

const nameStyle: CSSProperties = {
  margin: 0,
  fontSize: "23px",
  fontWeight: 700,
  letterSpacing: "0.5px",
  color: "#111827",
  lineHeight: 1.25,
};

const headlineStyle: CSSProperties = {
  margin: "4px 0 0",
  fontSize: "12.5px",
  color: ACCENT,
  fontWeight: 600,
};

const contactListStyle: CSSProperties = {
  margin: "10px 0 0",
  padding: 0,
  listStyle: "none",
  color: "#374151",
  fontSize: "11.5px",
};

const contactItemStyle: CSSProperties = {
  margin: "2px 0",
  wordBreak: "break-word",
};

const sideSectionStyle: CSSProperties = { marginTop: "16px" };

const mainSectionStyle: CSSProperties = { marginTop: "16px" };

const sectionTitleBase: CSSProperties = {
  margin: 0,
  paddingBottom: "3px",
  borderBottom: `1px solid #cbd5e1`,
  fontSize: "11.5px",
  fontWeight: 700,
  letterSpacing: "1px",
  textTransform: "uppercase",
  color: ACCENT,
};

const sectionBodyStyle: CSSProperties = { marginTop: "8px" };

const entryStyle: CSSProperties = { marginBottom: "11px" };

const entryHeaderStyle: CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "baseline",
  gap: "10px",
};

const entryTitleStyle: CSSProperties = {
  fontSize: "12.5px",
  fontWeight: 600,
  color: "#111827",
};

const entrySubtitleStyle: CSSProperties = {
  marginLeft: "6px",
  fontSize: "11.5px",
  color: "#4b5563",
};

const periodStyle: CSSProperties = {
  fontSize: "10.5px",
  color: "#6b7280",
  whiteSpace: "nowrap",
};

const paragraphStyle: CSSProperties = {
  margin: "3px 0 0",
  color: "#374151",
};

const bulletListStyle: CSSProperties = {
  margin: "4px 0 0",
  paddingLeft: "16px",
  color: "#374151",
};

const inlineLineStyle: CSSProperties = {
  margin: "0 0 5px",
  color: "#374151",
};

function Section({
  title,
  variant,
  children,
}: {
  title: string;
  variant: "side" | "main";
  children: ReactNode;
}) {
  return (
    <section
      className="resume-section"
      style={variant === "side" ? sideSectionStyle : mainSectionStyle}
    >
      <h2 style={sectionTitleBase}>{title}</h2>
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
 * Two-column modern layout: a tinted sidebar for contact/skills and a wide
 * main column for the narrative sections. Light colours keep it print-friendly.
 */
export function ModernTwo({ data }: { data: ResumeData }) {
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
    <article className="resume-doc resume-doc--modern" style={pageStyle}>
      <style>{PRINT_CSS}</style>

      <aside style={sidebarStyle}>
        <h1 style={nameStyle}>{name}</h1>
        {headline ? <p style={headlineStyle}>{headline}</p> : null}

        {contacts.length > 0 ? (
          <ul style={contactListStyle}>
            {contacts.map((value, index) => (
              <li key={index} style={contactItemStyle}>
                {value}
              </li>
            ))}
          </ul>
        ) : null}

        {skills.length > 0 ? (
          <Section title="技能" variant="side">
            {skills.map((item, index) => {
              const skill = readString(item, "name");
              const level = readString(item, "level");
              const keywords = readList(item, "keywords");
              return (
                <div className="resume-entry" key={index} style={{ marginBottom: "7px" }}>
                  {skill ? (
                    <div style={entryTitleStyle}>{skill}</div>
                  ) : null}
                  {level ? (
                    <div style={{ fontSize: "11px", color: "#4b5563" }}>{level}</div>
                  ) : null}
                  {keywords.length > 0 ? (
                    <div style={{ fontSize: "11px", color: "#6b7280" }}>
                      {keywords.join("、")}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </Section>
        ) : null}

        {languages.length > 0 ? (
          <Section title="语言能力" variant="side">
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

        {awards.length > 0 ? (
          <Section title="荣誉奖项" variant="side">
            {awards.map((item, index) => {
              const title = readString(item, "title");
              const awarder = readString(item, "awarder");
              const date = readString(item, "date");
              return (
                <div className="resume-entry" key={index} style={{ marginBottom: "7px" }}>
                  <div style={entryTitleStyle}>{title || "荣誉奖项"}</div>
                  {awarder ? (
                    <div style={{ fontSize: "11px", color: "#4b5563" }}>{awarder}</div>
                  ) : null}
                  {date ? (
                    <div style={{ fontSize: "10.5px", color: "#6b7280" }}>{date}</div>
                  ) : null}
                </div>
              );
            })}
          </Section>
        ) : null}
      </aside>

      <main style={mainStyle}>
        {summary ? (
          <Section title="个人简介" variant="main">
            <p style={paragraphStyle}>{summary}</p>
          </Section>
        ) : null}

        {work.length > 0 ? (
          <Section title="工作经历" variant="main">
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
          <Section title="教育经历" variant="main">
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
          <Section title="项目经历" variant="main">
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
      </main>
    </article>
  );
}

export default ModernTwo;
