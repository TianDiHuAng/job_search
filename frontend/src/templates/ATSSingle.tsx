import type { CSSProperties } from "react";

import type { ResumeData } from "../types/resume";
import {
  COLOR,
  FONT_STACK,
  PRINT_CSS,
  Section,
  EntryList,
  type EntryStyles,
  basicsOf,
  bulletListBase,
  contactParts,
  entryHeaderBase,
  entrySubtitleBase,
  entryTitleStyle,
  inlineLineBase,
  paragraphStyle,
  periodBase,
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
  color: COLOR.base,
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
  color: COLOR.ink,
};

const headlineStyle: CSSProperties = {
  margin: "4px 0 0",
  fontSize: "13px",
  color: COLOR.body,
};

const contactStyle: CSSProperties = {
  margin: "6px 0 0",
  fontSize: "11.5px",
  color: COLOR.muted,
};

const sectionStyle: CSSProperties = { marginTop: "14px" };

const sectionTitleStyle: CSSProperties = {
  margin: 0,
  paddingBottom: "3px",
  borderBottom: `1px solid ${COLOR.rule}`,
  fontSize: "12px",
  fontWeight: 700,
  letterSpacing: "1px",
  textTransform: "uppercase",
  color: COLOR.ink,
};

const inlineLineStyle: CSSProperties = inlineLineBase;

/** ATS spacing/typography layered over the shared entry tokens. */
const entryStyles: EntryStyles = {
  entry: { marginBottom: "10px" },
  header: { ...entryHeaderBase, gap: "12px" },
  title: entryTitleStyle,
  subtitle: { ...entrySubtitleBase, fontSize: "12px" },
  period: { ...periodBase, fontSize: "11px" },
  paragraph: paragraphStyle,
  bullets: { ...bulletListBase, paddingLeft: "18px" },
};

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
        <Section title="个人简介" titleStyle={sectionTitleStyle} style={sectionStyle}>
          <p style={paragraphStyle}>{summary}</p>
        </Section>
      ) : null}

      {work.length > 0 ? (
        <Section title="工作经历" titleStyle={sectionTitleStyle} style={sectionStyle}>
          <EntryList kind="work" items={work} styles={entryStyles} />
        </Section>
      ) : null}

      {education.length > 0 ? (
        <Section title="教育经历" titleStyle={sectionTitleStyle} style={sectionStyle}>
          <EntryList kind="education" items={education} styles={entryStyles} />
        </Section>
      ) : null}

      {projects.length > 0 ? (
        <Section title="项目经历" titleStyle={sectionTitleStyle} style={sectionStyle}>
          <EntryList kind="projects" items={projects} styles={entryStyles} />
        </Section>
      ) : null}

      {skills.length > 0 ? (
        <Section title="技能" titleStyle={sectionTitleStyle} style={sectionStyle}>
          {skills.map((item, index) => {
            const skill = readString(item, "name");
            const level = readString(item, "level");
            const keywords = readList(item, "keywords");
            return (
              <p key={index} style={inlineLineStyle}>
                {skill ? <span style={entryTitleStyle}>{skill}</span> : null}
                {level ? (
                  <span style={{ ...entrySubtitleBase, fontSize: "12px" }}>
                    {level}
                  </span>
                ) : null}
                {keywords.length > 0 ? (
                  <span style={{ ...entrySubtitleBase, fontSize: "12px" }}>
                    {keywords.join("、")}
                  </span>
                ) : null}
              </p>
            );
          })}
        </Section>
      ) : null}

      {awards.length > 0 ? (
        <Section title="荣誉奖项" titleStyle={sectionTitleStyle} style={sectionStyle}>
          {awards.map((item, index) => {
            const title = readString(item, "title");
            const awarder = readString(item, "awarder");
            const date = readString(item, "date");
            const summaryText = readString(item, "summary");
            return (
              <div className="resume-entry" key={index} style={entryStyles.entry}>
                <div style={entryStyles.header}>
                  <div>
                    <span style={entryStyles.title}>{title || "荣誉奖项"}</span>
                    {awarder ? (
                      <span style={entryStyles.subtitle}>{awarder}</span>
                    ) : null}
                  </div>
                  {date ? <span style={entryStyles.period}>{date}</span> : null}
                </div>
                {summaryText ? (
                  <p style={entryStyles.paragraph}>{summaryText}</p>
                ) : null}
              </div>
            );
          })}
        </Section>
      ) : null}

      {languages.length > 0 ? (
        <Section title="语言能力" titleStyle={sectionTitleStyle} style={sectionStyle}>
          {languages.map((item, index) => {
            const language = readString(item, "language");
            const fluency = readString(item, "fluency");
            return (
              <p key={index} style={inlineLineStyle}>
                <span style={entryTitleStyle}>{language || "语言"}</span>
                {fluency ? (
                  <span style={{ ...entrySubtitleBase, fontSize: "12px" }}>
                    {fluency}
                  </span>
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
