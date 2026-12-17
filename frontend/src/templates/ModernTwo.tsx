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
  display: "grid",
  gridTemplateColumns: "35% 65%",
  background: "#ffffff",
  color: COLOR.base,
  fontFamily: FONT_STACK,
  fontSize: "12px",
  lineHeight: 1.55,
};

const sidebarStyle: CSSProperties = {
  background: "#eef5f4",
  padding: "14mm 7mm",
  color: COLOR.base,
};

const mainStyle: CSSProperties = {
  padding: "14mm 10mm 14mm 9mm",
};

const nameStyle: CSSProperties = {
  margin: 0,
  fontSize: "23px",
  fontWeight: 700,
  letterSpacing: "0.5px",
  color: COLOR.ink,
  lineHeight: 1.25,
};

const headlineStyle: CSSProperties = {
  margin: "4px 0 0",
  fontSize: "12.5px",
  color: COLOR.accent,
  fontWeight: 600,
};

const contactListStyle: CSSProperties = {
  margin: "10px 0 0",
  padding: 0,
  listStyle: "none",
  color: COLOR.body,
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
  borderBottom: "1px solid #cbd5e1",
  fontSize: "11.5px",
  fontWeight: 700,
  letterSpacing: "1px",
  textTransform: "uppercase",
  color: COLOR.accent,
};

const inlineLineStyle: CSSProperties = { ...inlineLineBase, margin: "0 0 5px" };

/** Modern spacing/typography layered over the shared entry tokens. */
const entryStyles: EntryStyles = {
  entry: { marginBottom: "11px" },
  header: { ...entryHeaderBase, gap: "10px" },
  title: entryTitleStyle,
  subtitle: { ...entrySubtitleBase, fontSize: "11.5px" },
  period: { ...periodBase, fontSize: "10.5px" },
  paragraph: paragraphStyle,
  bullets: { ...bulletListBase, paddingLeft: "16px" },
};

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
          <Section title="技能" titleStyle={sectionTitleBase} style={sideSectionStyle}>
            {skills.map((item, index) => {
              const skill = readString(item, "name");
              const level = readString(item, "level");
              const keywords = readList(item, "keywords");
              return (
                <div className="resume-entry" key={index} style={{ marginBottom: "7px" }}>
                  {skill ? <div style={entryTitleStyle}>{skill}</div> : null}
                  {level ? (
                    <div style={{ fontSize: "11px", color: COLOR.muted }}>
                      {level}
                    </div>
                  ) : null}
                  {keywords.length > 0 ? (
                    <div style={{ fontSize: "11px", color: COLOR.subtle }}>
                      {keywords.join("、")}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </Section>
        ) : null}

        {languages.length > 0 ? (
          <Section title="语言能力" titleStyle={sectionTitleBase} style={sideSectionStyle}>
            {languages.map((item, index) => {
              const language = readString(item, "language");
              const fluency = readString(item, "fluency");
              return (
                <p key={index} style={inlineLineStyle}>
                  <span style={entryTitleStyle}>{language || "语言"}</span>
                  {fluency ? (
                    <span style={entryStyles.subtitle}>{fluency}</span>
                  ) : null}
                </p>
              );
            })}
          </Section>
        ) : null}

        {awards.length > 0 ? (
          <Section title="荣誉奖项" titleStyle={sectionTitleBase} style={sideSectionStyle}>
            {awards.map((item, index) => {
              const title = readString(item, "title");
              const awarder = readString(item, "awarder");
              const date = readString(item, "date");
              return (
                <div className="resume-entry" key={index} style={{ marginBottom: "7px" }}>
                  <div style={entryTitleStyle}>{title || "荣誉奖项"}</div>
                  {awarder ? (
                    <div style={{ fontSize: "11px", color: COLOR.muted }}>
                      {awarder}
                    </div>
                  ) : null}
                  {date ? (
                    <div style={{ fontSize: "10.5px", color: COLOR.subtle }}>
                      {date}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </Section>
        ) : null}
      </aside>

      <main style={mainStyle}>
        {summary ? (
          <Section title="个人简介" titleStyle={sectionTitleBase} style={mainSectionStyle}>
            <p style={paragraphStyle}>{summary}</p>
          </Section>
        ) : null}

        {work.length > 0 ? (
          <Section title="工作经历" titleStyle={sectionTitleBase} style={mainSectionStyle}>
            <EntryList kind="work" items={work} styles={entryStyles} />
          </Section>
        ) : null}

        {education.length > 0 ? (
          <Section title="教育经历" titleStyle={sectionTitleBase} style={mainSectionStyle}>
            <EntryList kind="education" items={education} styles={entryStyles} />
          </Section>
        ) : null}

        {projects.length > 0 ? (
          <Section title="项目经历" titleStyle={sectionTitleBase} style={mainSectionStyle}>
            <EntryList kind="projects" items={projects} styles={entryStyles} />
          </Section>
        ) : null}
      </main>
    </article>
  );
}

export default ModernTwo;
