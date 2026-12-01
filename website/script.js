const $=s=>document.querySelector(s);
let squad="4 SQUAD", cursor=0, busy=false;
const output=$("#output"), notice=$("#notice");
document.querySelectorAll(".choice").forEach(b=>b.addEventListener("click",()=>{
 document.querySelectorAll(".choice").forEach(x=>x.classList.remove("selected"));
 b.classList.add("selected"); squad=b.dataset.squad;
}));
function line(item){const row=document.createElement("div");row.className="logline";const t=document.createElement("span");t.className="logtime";t.textContent=item.time;const v=document.createElement("span");v.textContent=item.text;row.append(t,v);output.append(row);output.scrollTop=output.scrollHeight}
function setState(s){const running=s==="RUNNING";$("#state").textContent=s;$(".status").classList.toggle("off",!running);$("#run").disabled=running;$("#stop").disabled=!running;$("#response").disabled=!running;$("#input-form button").disabled=!running;$("#response").placeholder=running?"Type only the response requested by app.py…":"Start the app before sending input…"}
async function api(url,body){const r=await fetch(url,{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(body):undefined});const d=await r.json();if(!r.ok)throw Error(d.error||"Request failed");return d}
async function poll(){try{const d=await api("/api/logs?after="+cursor);setState(d.status);d.logs.forEach(x=>{line(x);cursor=Math.max(cursor,x.id)});}catch(e){notice.textContent=e.message}setTimeout(poll,900)}
$("#run").onclick=async()=>{const guild=$("#guild").value.trim();if(!guild){notice.textContent="Enter a Guild ID first.";return}try{notice.textContent="Preparing private Termux copy and starting app.py…";$("#run").disabled=true;const d=await api("/api/run",{squad,guild_id:guild});notice.textContent="Started • PID "+d.pid;setState("RUNNING")}catch(e){notice.textContent=e.message;setState("STOPPED")}};
$("#stop").onclick=async()=>{try{await api("/api/stop");notice.textContent="Stop signal sent."}catch(e){notice.textContent=e.message}};
$("#input-form").onsubmit=async e=>{e.preventDefault();const input=$("#response"),value=input.value;if(!value.trim())return;if($("#state").textContent!=="RUNNING"){notice.textContent="app.py is stopped. Press RUN APP first.";return}try{await api("/api/input",{value});input.value="";notice.textContent="Response sent to app.py."}catch(err){notice.textContent=err.message}};
$("#clear").onclick=()=>{output.replaceChildren();cursor=0};
poll();
