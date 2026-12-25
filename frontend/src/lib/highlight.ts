/** Quiet syntax highlighting without a dependency: comments, strings and keywords, nothing else.
    It only splits the text into spans, so the code shown (and copied) is always exactly the code given. */

export interface Token {
  text: string;
  kind?: "comment" | "string" | "keyword";
}

const words = (list: string) => new Set(list.split(" "));
const PYTHON = words("and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield match case");
const SCRIPT = words("abstract any as async await boolean break case catch class const continue default delete do else enum export extends false finally for from function if implements import in instanceof interface let new null number of private protected public readonly return static string super switch this throw true try type typeof undefined var void while yield");
const SQL = words("select from where insert into values update set delete create table index view join left right inner outer on as and or not null primary key references order by group having limit offset union all distinct case when then else end begin commit exists in is like between default");
const SHELL = words("if then else elif fi for in do done while case esac function return export local echo cd param foreach try catch finally throw");
const SYSTEMS = words("auto bool break case char class const continue crate default defer do double else enum extern false float fn for func go if impl import int interface let loop long match mod mut namespace new nil null package private protected pub public range ref return self Self short signed sizeof static string struct super switch template this throw trait true type typedef union unsafe unsigned use using var virtual void where while");

const LANGUAGES = new Map<string, { keywords: Set<string>; comment: string; caseless?: boolean }>(); // a Map: "constructor" is no language
const HASH = "#[^\\n]*";
const SLASH = "//[^\\n]*|/\\*[\\s\\S]*?\\*/";
for (const name of ["python", "py"]) LANGUAGES.set(name, { keywords: PYTHON, comment: HASH });
for (const name of ["javascript", "js", "jsx", "typescript", "ts", "tsx"]) LANGUAGES.set(name, { keywords: SCRIPT, comment: SLASH });
for (const name of ["bash", "sh", "shell", "powershell", "ps1", "zsh"]) LANGUAGES.set(name, { keywords: SHELL, comment: HASH });
for (const name of ["c", "cpp", "c++", "csharp", "cs", "go", "java", "kotlin", "rust", "rs", "swift"]) LANGUAGES.set(name, { keywords: SYSTEMS, comment: SLASH });
LANGUAGES.set("sql", { keywords: SQL, comment: "--[^\\n]*|/\\*[\\s\\S]*?\\*/", caseless: true });
LANGUAGES.set("json", { keywords: words("true false null"), comment: "(?!)" });
for (const name of ["yaml", "yml", "toml", "ini"]) LANGUAGES.set(name, { keywords: words("true false null yes no"), comment: HASH });

const STRINGS = "\"\"\"[\\s\\S]*?\"\"\"|'''[\\s\\S]*?'''|\"(?:\\\\.|[^\"\\\\\\n])*\"|'(?:\\\\.|[^'\\\\\\n])*'|`(?:\\\\.|[^`\\\\])*`";
/** Long output is shown plain: highlighting it on every streamed token would cost more than it helps. */
const MAX_LENGTH = 20_000;

export function highlight(code: string, language?: string): Token[] {
  const rules = LANGUAGES.get((language ?? "").toLowerCase());
  if (!rules || code.length > MAX_LENGTH) return [{ text: code }];
  // Strings first, so a "#" or "//" inside one is not taken for a comment.
  const pattern = new RegExp(`(${STRINGS})|(${rules.comment})|([A-Za-z_][A-Za-z0-9_]*)`, "g");
  const tokens: Token[] = [];
  let plain = "";
  let last = 0;
  const push = (token: Token) => {
    if (plain) tokens.push({ text: plain });
    plain = "";
    tokens.push(token);
  };
  for (const match of code.matchAll(pattern)) {
    plain += code.slice(last, match.index);
    last = match.index + match[0].length;
    if (match[1]) push({ text: match[1], kind: "string" });
    else if (match[2]) push({ text: match[2], kind: "comment" });
    else if (rules.keywords.has(rules.caseless ? match[0].toLowerCase() : match[0])) push({ text: match[0], kind: "keyword" });
    else plain += match[0];
  }
  plain += code.slice(last);
  if (plain) tokens.push({ text: plain });
  return tokens;
}
