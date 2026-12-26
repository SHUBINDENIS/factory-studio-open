"use strict";
const esc=v=>String(v??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
// All model text is escaped at the leaves. Only the renderer supplies tags.
function webLink(url,label,fallback=label){
  if(typeof url==="string"&&/^https?:\/\/(?![/?#])(?![^/?#]*@)[^\s\\<>"\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+$/i.test(url)){
    try{
      const link=new URL(url);
      if(!link.username&&!link.password&&["http:","https:"].includes(link.protocol))
        return `<a href="${esc(link.href)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${esc(label)}</a>`;
    }catch{}
  }
  return esc(fallback);
}
function inline(text,depth=0){
  if(depth>=4)return esc(text);
  const tokens=/`([^`\n]+)`|!?\[([^\]\n]{1,512})\]\(([^()\s]{1,2048})\)|(\*\*|__|\*|_)(?!\s)([^\n]{1,2048}?)\4/g;
  let html="",pos=0;
  for(const match of text.matchAll(tokens)){
    const [raw,code,label,url,mark,body]=match;
    html+=esc(text.slice(pos,match.index));
    pos=match.index+raw.length;
    if(code)html+="<code>"+esc(code)+"</code>";
    else if(label)html+=raw.startsWith("!")?esc(raw):webLink(url,label,raw);
    else if(mark.startsWith("_")&&(/\w/.test(text[match.index-1]||"")||/\w/.test(text[pos]||"")))html+=esc(raw);
    else{
      const tag=mark.length===2?"strong":"em";
      html+=`<${tag}>${inline(body,depth+1)}</${tag}>`;
    }
  }
  return html+esc(text.slice(pos));
}
function markdown(text){
  const lines=text.replace(/\r\n?/g,"\n").split("\n");
  const heading=/^ {0,3}(#{1,6})\s+(.+)/,fence=/^ {0,3}(`{3,}|~{3,})(.*)$/;
  const item=/^\s*([-*+]|\d+[.)])\s+(.+)/,quote=/^ {0,3}> ?/;
  const cells=line=>line.trim().replace(/^\||\|$/g,"").split("|").map(v=>v.trim());
  const isTable=i=>lines[i].includes("|")&&lines[i+1]?.includes("|")&&cells(lines[i+1]).every(v=>/^:?-{3,}:?$/.test(v));
  let i=0,html="";
  while(i<lines.length){
    const line=lines[i++];
    if(!line.trim())continue;
    let m;
    if((m=line.match(fence))){
      const end=new RegExp("^ {0,3}"+m[1][0]+"{"+m[1].length+",}\\s*$");
      const start=i;
      while(i<lines.length&&!end.test(lines[i]))i++;
      html+=`<pre tabindex="0"><code>${esc(lines.slice(start,i).join("\n"))}</code></pre>`;
      i++;
    }else if((m=line.match(heading))){
      const level=Math.min(6,3+m[1].length);
      html+=`<h${level}>${inline(m[2].replace(/\s+#+\s*$/,""))}</h${level}>`;
    }else if(quote.test(line)){
      const rows=[line.replace(quote,"")];
      while(i<lines.length&&quote.test(lines[i]))rows.push(lines[i++].replace(quote,""));
      html+="<blockquote>"+rows.map(row=>inline(row)).join("<br>")+"</blockquote>";
    }else if((m=line.match(item))){
      const numbered=/^\d/.test(m[1]),tag=numbered?"ol":"ul";
      html+=`<${tag}${numbered?' start="'+parseInt(m[1],10)+'"':""}>`;
      do{
        html+="<li>"+inline(m[2])+"</li>";
        m=lines[i]?.match(item);
        if(!m||/^\d/.test(m[1])!==numbered)break;
        i++;
      }while(true);
      html+="</"+tag+">";
    }else if(isTable(i-1)){
      const row=(s,tag)=>"<tr>"+cells(s).map(v=>`<${tag}>${inline(v)}</${tag}>`).join("")+"</tr>";
      html+='<div class="table" tabindex="0" role="region" aria-label="'+T("Table")+'"><table><thead>'+row(line,"th")+"</thead><tbody>";
      i++;
      while(i<lines.length&&lines[i].includes("|")&&!fence.test(lines[i]))html+=row(lines[i++],"td");
      html+="</tbody></table></div>";
    }else{
      const rows=[line];
      while(i<lines.length&&lines[i].trim()&&![heading,fence,quote,item].some(re=>re.test(lines[i]))&&!isTable(i))rows.push(lines[i++]);
      html+="<p>"+rows.map(row=>inline(row)).join("<br>")+"</p>";
    }
  }
  return '<div class="markdown">'+html+'</div>';
}
