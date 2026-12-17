import './live-scores.jsx';
import React,{useEffect,useMemo,useState} from 'react';import{createRoot}from'react-dom/client';import{Menu,X,CalendarDays,Trophy,Shield,Newspaper,MapPin,Users,Search,ArrowUpRight,ChevronDown,ChevronRight,Clock3,LockKeyhole,Plus,LogOut,LayoutDashboard,CheckCircle2,AlertCircle,Filter,ChartNoAxesCombined}from'lucide-react';import'./style.css';
const API=import.meta.env.VITE_API_URL||'http://localhost:8000/api';
async function request(path,opts={}){const token=localStorage.getItem('ne_token');const isForm=opts.body instanceof FormData;const headers={...(isForm?{}:{'Content-Type':'application/json'}),...(token?{Authorization:`Bearer ${token}`} :{}),...(opts.headers||{})};const res=await fetch(API+path,{...opts,headers});if(!res.ok){const e=await res.json().catch(()=>({detail:'Request failed'}));throw Error(e.detail||'Request failed')}return res.status===204?null:res.json()}
const fallbackComps=[...['Zone A','Zone B'].map(zone=>({name:"Men's Regional League",category:'Men',level:'Regional',zone,season:'2026/27',status:'Setup'})),...['Zone A','Zone B','Zone C','Zone D'].map(zone=>({name:"Men's County League",category:'Men',level:'County',zone,season:'2026/27',status:'Setup'})),...['Zone A','Zone B','Zone C','Zone D'].map(zone=>({name:"Men's Sub-County League",category:'Men',level:'Sub-County',zone,season:'2026/27',status:'Setup'})),{name:"Women's Regional League",category:'Women',level:'Regional',zone:'Branch-wide',season:'2026/27',status:'Setup'},{name:"Women's County League",category:'Women',level:'County',zone:'Branch-wide',season:'2026/27',status:'Setup'},{name:'Youth League',category:'Youth',level:'Youth',zone:'Branch-wide',season:'2026/27',status:'Setup'}].map((c,i)=>({...c,id:i+1}));

const LINEUP_FORMATIONS = {
 "4-3-3":[["GK","Goalkeeper"],["LB","Left Back"],["LCB","Left Centre Back"],["RCB","Right Centre Back"],["RB","Right Back"],["LCM","Left Centre Midfield"],["CM","Centre Midfield"],["RCM","Right Centre Midfield"],["LW","Left Wing"],["ST","Striker"],["RW","Right Wing"]],
 "4-4-2":[["GK","Goalkeeper"],["LB","Left Back"],["LCB","Left Centre Back"],["RCB","Right Centre Back"],["RB","Right Back"],["LM","Left Midfield"],["LCM","Left Centre Midfield"],["RCM","Right Centre Midfield"],["RM","Right Midfield"],["LST","Left Striker"],["RST","Right Striker"]],
 "4-2-3-1":[["GK","Goalkeeper"],["LB","Left Back"],["LCB","Left Centre Back"],["RCB","Right Centre Back"],["RB","Right Back"],["LDM","Left Defensive Midfield"],["RDM","Right Defensive Midfield"],["LW","Left Wing"],["CAM","Attacking Midfield"],["RW","Right Wing"],["ST","Striker"]],
 "3-5-2":[["GK","Goalkeeper"],["LCB","Left Centre Back"],["CB","Centre Back"],["RCB","Right Centre Back"],["LWB","Left Wing Back"],["LCM","Left Centre Midfield"],["CM","Centre Midfield"],["RCM","Right Centre Midfield"],["RWB","Right Wing Back"],["LST","Left Striker"],["RST","Right Striker"]]
};

function PageHeader({eyebrow,title,desc}){return <div className="page-header"><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{desc}</p></div>}

function RosterStatusPanel(){
 const [report,setReport]=useState(null),[loading,setLoading]=useState(true),[error,setError]=useState('');
 useEffect(()=>{let active=true;request('/football/sources/status').then(data=>{if(active)setReport(data)})
  .catch(e=>{if(active)setError(e.message)})
  .finally(()=>{if(active)setLoading(false)});return()=>{active=false}},[]);
 return <div className="admin-grid"><div className="admin-form wide">
  <h3>Roster and provider status (read-only)</h3>
  <p className="admin-hint">Provider previews are advisory. They cannot enroll or create clubs. A passing evidence gate requires a pinned, independently reviewed season registration roster.</p>
  {loading&&<p>Loading competition statuses and available provider previews...</p>}
  {error&&<p className="error" role="alert">{error}</p>}
  {report?.competitions?.map(c=><div className="admin-record" key={c.competition_id} style={{display:'block'}}>
   <div className="admin-record-main"><div><b>{c.name} — {c.zone}</b>
    <small>{c.category} · {c.level} · {c.season} · ID {c.competition_id}</small></div></div>
   <p className="admin-hint">Source: {c.source_status} · {c.provider.linked?`Provider league ${c.provider.league_id} / ${c.provider.season}`:'No verified provider link'} · Read-only: {c.read_only?'Yes':'No'}</p>
   <p className="admin-hint">Enrolled clubs: {c.enrollment.enrolled_clubs} · Provider club links: {c.provider.mapped_clubs} · Matches: {c.matches.total} (provider imported: {c.matches.provider_imported}, manually locked: {c.matches.manual_locked})</p>
   <p className="admin-hint">Roster writes: {c.roster_writes_enabled?'operator enabled':'off'} · Auto-enroll: {c.auto_enroll_enabled?'operator enabled':'off'} · Evidence gate: {c.evidence_gate} · Provider preview: {c.preview_status}</p>
   {(c.source_candidates||[]).filter(t=>t.review_required).map((t,i)=><p className="admin-hint" key={`source-${i}`}>Source candidate (unverified): {t.name} — {t.exact_club_id?`local club ${t.exact_club_id} (still review required)`:'unmatched / ambiguous; review required'}</p>)}
   {c.preview&&<><p className="admin-hint">Preview: {c.preview.summary.add} eligible adds · {c.preview.summary.skip} already enrolled · {c.preview.summary.review} require review</p>
    {c.preview.teams.filter(t=>t.action==='review').map((t,i)=><p className="admin-hint" key={`${t.provider_team_id??'unknown'}-${i}`}>Review / unmatched: {t.name} — {t.reason}{t.club_id?` (local club ${t.club_id})`:''}</p>)}
   </>}
  </div>)}
 </div></div>
}

function Admin({dash,setDash,load,setAdmin,go}){
 const [tab,setTab]=useState('Overview'),[items,setItems]=useState({competitions:[],clubs:[],players:[],matches:[],news:[]}),[registrations,setRegistrations]=useState([]),[editing,setEditing]=useState(null),[draft,setDraft]=useState({}),[badge,setBadge]=useState(null),[notice,setNotice]=useState(''),[localError,setLocalError]=useState(''),[eventMatch,setEventMatch]=useState(''),[entryCompetition,setEntryCompetition]=useState(''),[entryClub,setEntryClub]=useState(''),[entries,setEntries]=useState([]),[fixtureEntries,setFixtureEntries]=useState([]),[fixtureHasGroups,setFixtureHasGroups]=useState(false),[fixtureEntriesLoading,setFixtureEntriesLoading]=useState(false),[groupCompetition,setGroupCompetition]=useState(''),[groups,setGroups]=useState([]),[groupEntries,setGroupEntries]=useState([]),[groupName,setGroupName]=useState(''),[groupSortOrder,setGroupSortOrder]=useState('0'),[regFilter,setRegFilter]=useState('Pending'),[transferDraft,setTransferDraft]=useState({player_id:'',new_club_id:'',shirt_number:'',notes:''}),[eventDraft,setEventDraft]=useState({minute:0,event_type:'Goal',club_id:'',player_id:'',notes:''}),[lineupClub,setLineupClub]=useState(''),[lineupSeason,setLineupSeason]=useState('2026/27'),[lineupFormation,setLineupFormation]=useState('4-3-3'),[lineupSelections,setLineupSelections]=useState({}),[lineupLoading,setLineupLoading]=useState(false),[lineupSaving,setLineupSaving]=useState(false);
 const refresh=async()=>{try{const [c,b,p,m,n,d,r]=await Promise.all([request('/competitions'),request('/clubs'),request('/players'),request('/matches'),request('/news?all_items=true'),request('/dashboard'),request('/registrations')]);setItems({competitions:c,clubs:b,players:p,matches:m,news:n});setRegistrations(r);setDash(d)}catch(e){setLocalError(e.message)}};
 useEffect(()=>{refresh()},[]);
 useEffect(()=>{
  if(editing?.kind!=='match'||!draft.competition_id){
   setFixtureEntries([]);setFixtureHasGroups(false);setFixtureEntriesLoading(false);return
  }
  let active=true;
  setFixtureEntriesLoading(true);
  Promise.all([
   request(`/competitions/${draft.competition_id}/clubs`),
   request(`/competitions/${draft.competition_id}/groups`)
  ]).then(([clubs,groups])=>{
   if(active){setFixtureEntries(clubs);setFixtureHasGroups(groups.length>0)}
  }).catch(e=>{
   if(active){setFixtureEntries([]);setFixtureHasGroups(false);setLocalError(e.message)}
  }).finally(()=>{if(active)setFixtureEntriesLoading(false)});
  return ()=>{active=false};
 },[editing?.kind,draft.competition_id]);
 const blank={competition:{name:'',category:'Men',level:'Regional',zone:'Zone A',season:'2026/27',status:'Setup',description:''},club:{name:'',nickname:'',home_ground:'To be confirmed',sub_county:'Nairobi East',badge_url:'',description:'',verified:false},player:{club_id:'',full_name:'',shirt_number:'',position:'Forward',photo_url:'',season:'2026/27'},match:{competition_id:'',home_club_id:'',away_club_id:'',kickoff:'',venue:'',status:'Scheduled',home_score:'',away_score:'',round_name:'Matchday',notes:''},news:{title:'',category:'Announcement',body:'',published:false}};
 const apiPath={competition:'/competitions',club:'/clubs',player:'/players',match:'/matches',news:'/news'};
 const startEdit=(kind,item)=>{setEditing({kind,id:item?.id||null});setDraft(item?{...item,kickoff:item.kickoff?new Date(item.kickoff).toISOString().slice(0,16):item.kickoff}:{...blank[kind]});setBadge(null);setLocalError('');setNotice('')};
 const submit=async(e)=>{e.preventDefault();if(!editing)return;const {kind,id}=editing;let body={...draft};if(kind==='player'){if(body.shirt_number!==''){const shirtNumber=Number(body.shirt_number);if(!Number.isInteger(shirtNumber)||shirtNumber<1||shirtNumber>99){setLocalError('Shirt number must be a whole number from 1 to 99.');return}body.shirt_number=shirtNumber}else{body.shirt_number=null}if(id){delete body.club_id;delete body.season}else{body.club_id=Number(body.club_id)}}if(kind==='match'){
   const homeId=Number(body.home_club_id),awayId=Number(body.away_club_id);
   const home=fixtureEntries.find(c=>Number(c.id)===homeId);
   const away=fixtureEntries.find(c=>Number(c.id)===awayId);
   if(!home||!away){setLocalError('Select both clubs from the selected competition.');return}
   if(homeId===awayId){setLocalError('Home and Away clubs must be different.');return}
   if(fixtureHasGroups&&(!home.group_id||!away.group_id||home.group_id!==away.group_id)){
    setLocalError('Both clubs must belong to the same competition group.');return
   }
   body.competition_id=Number(body.competition_id);body.home_club_id=homeId;body.away_club_id=awayId;body.home_score=body.home_score===''?null:Number(body.home_score);body.away_score=body.away_score===''?null:Number(body.away_score)}
  try{const saved=await request(apiPath[kind]+(id?`/${id}`:''),{method:id?'PUT':'POST',body:JSON.stringify(body)});if(kind==='club'&&badge&&saved.id){const fd=new FormData();fd.append('file',badge);await request(`/clubs/${saved.id}/badge`,{method:'POST',body:fd,headers:{}})}setNotice(`${kind[0].toUpperCase()+kind.slice(1)} ${id?'updated':'created'} successfully.`);setEditing(null);setDraft({});setBadge(null);await refresh();await load()}catch(e){setLocalError(e.message)}};
 const remove=async(kind,id)=>{if(kind==='player'){setLocalError('Players cannot be deleted because registration history must be preserved. Use the Registrations tab to release a player.');return}if(!confirm(`Delete this ${kind}? This action cannot be undone.`))return;try{await request(`${apiPath[kind]}/${id}`,{method:'DELETE'});setNotice('Record deleted.');await refresh();await load()}catch(e){setLocalError(e.message)}};
 const loadEntries=async(id)=>{if(!id){setEntries([]);return}try{setEntries(await request(`/competitions/${id}/clubs`))}catch(e){setLocalError(e.message)}};
 const addEntry=async(e)=>{e.preventDefault();try{await request(`/competitions/${entryCompetition}/clubs/${entryClub}`,{method:'POST'});await loadEntries(entryCompetition);setNotice('Club added to competition.')}catch(e){setLocalError(e.message)}};
 const removeEntry=async(clubId)=>{try{await request(`/competitions/${entryCompetition}/clubs/${clubId}`,{method:'DELETE'});await loadEntries(entryCompetition);setNotice('Club removed from competition.')}catch(e){setLocalError(e.message)}};
 const loadGroups=async(id)=>{
  if(!id){setGroups([]);setGroupEntries([]);return}
  try{
   const [g,c]=await Promise.all([
    request(`/competitions/${id}/groups`),
    request(`/competitions/${id}/clubs`)
   ]);
   setGroups(g);
   setGroupEntries(c);
  }catch(e){setLocalError(e.message)}
 };
 const createGroup=async(e)=>{
  e.preventDefault();
  if(!groupCompetition){setLocalError('Select a competition first.');return}
  if(!groupName.trim()){setLocalError('Enter a group name.');return}
  try{
   await request(`/competitions/${groupCompetition}/groups`,{
    method:'POST',
    body:JSON.stringify({name:groupName.trim(),sort_order:Number(groupSortOrder)})
   });
   setGroupName('');
   setGroupSortOrder('0');
   setNotice('Competition group created successfully.');
   setLocalError('');
   await loadGroups(groupCompetition);
  }catch(e){setLocalError(e.message)}
 };
 const assignGroup=async(clubId,value)=>{
  try{
   await request(`/competitions/${groupCompetition}/clubs/${clubId}/group`,{
    method:'PUT',
    body:JSON.stringify({group_id:value===''?null:Number(value)})
   });
   setNotice('Club group assignment updated.');
   setLocalError('');
   await loadGroups(groupCompetition);
  }catch(e){
   setLocalError(e.message);
   await loadGroups(groupCompetition);
  }
 };
 const deleteGroup=async(group)=>{
  if(!confirm(`Delete ${group.name}? Only empty groups can be deleted.`))return;
  try{
   await request(`/competitions/${groupCompetition}/groups/${group.id}`,{method:'DELETE'});
   setNotice(`${group.name} deleted successfully.`);
   setLocalError('');
   await loadGroups(groupCompetition);
  }catch(e){setLocalError(e.message)}
 };
 const addEvent=async(e)=>{
  e.preventDefault();
  if(!eventSelectedMatch){setLocalError('Select a valid match.');return}
  if(eventDraft.club_id&&!eventTeams.some(c=>Number(c.id)===Number(eventDraft.club_id))){setLocalError('Select one of the two teams playing in this match.');return}
  if(eventDraft.player_id&&!eventPlayers.some(p=>Number(p.id)===Number(eventDraft.player_id))){setLocalError('Select a player with an approved registration for this team and competition season.');return}
  try{
   await request(`/matches/${eventMatch}/events`,{method:'POST',body:JSON.stringify({...eventDraft,minute:Number(eventDraft.minute),club_id:eventDraft.club_id?Number(eventDraft.club_id):null,player_id:eventDraft.player_id?Number(eventDraft.player_id):null})});
   setNotice('Match event recorded and live update broadcast.');
   setEventDraft({minute:0,event_type:'Goal',club_id:'',player_id:'',notes:''});
   await refresh();await load()
  }catch(e){setLocalError(e.message)}
 };
 const registrationAction=async(id,action)=>{
  const labels={approve:'approve this registration',reject:'reject this registration',release:'release this player'};
  if(!confirm(`Are you sure you want to ${labels[action]}?`))return;
  try{await request(`/registrations/${id}/${action}`,{method:'POST',body:JSON.stringify({notes:''})});setNotice(`Registration ${action}d successfully.`);setLocalError('');await refresh();await load()}catch(e){setLocalError(e.message)}
 };
 const submitTransfer=async(e)=>{
  e.preventDefault();
  const player=items.players.find(p=>String(p.id)===String(transferDraft.player_id));
  if(!player){setLocalError('Select a valid player.');return}
  if(!transferDraft.new_club_id){setLocalError('Select the destination club.');return}
  if(transferDraft.shirt_number!==''){
   const shirtNumber=Number(transferDraft.shirt_number);
   if(!Number.isInteger(shirtNumber)||shirtNumber<1||shirtNumber>99){setLocalError('Shirt number must be a whole number from 1 to 99.');return}
  }
  if(Number(transferDraft.new_club_id)===Number(player.club_id)){setLocalError('The destination must be different from the current club.');return}
  try{
   await request(`/players/${player.id}/transfer`,{method:'POST',body:JSON.stringify({new_club_id:Number(transferDraft.new_club_id),season:player.season,shirt_number:transferDraft.shirt_number===''?null:Number(transferDraft.shirt_number),notes:transferDraft.notes})});
   setNotice(`Transfer request for ${player.full_name} submitted for approval.`);
   setLocalError('');
   setTransferDraft({player_id:'',new_club_id:'',shirt_number:'',notes:''});
   await refresh();
   await load();
  }catch(e){setLocalError(e.message)}
 };
 const loadLineup=async(clubId,season)=>{
  if(!clubId||!season){setLineupSelections({});setLineupFormation('4-3-3');return}
  setLineupLoading(true);
  setLocalError('');
  try{
   const data=await request(`/clubs/${clubId}/lineup?season=${encodeURIComponent(season)}`);
   setLineupFormation(data.formation||'4-3-3');
   const selected={};
   (data.players||[]).forEach(p=>{selected[p.slot]=String(p.player_id)});
   setLineupSelections(selected);
   if(data.valid===false&&data.players?.length===0&&data.message)setNotice(data.message);
  }catch(e){
   setLineupSelections({});
   setLineupFormation('4-3-3');
   setLocalError(e.message);
  }finally{setLineupLoading(false)}
 };
 const saveLineup=async(e)=>{
  e.preventDefault();
  if(!lineupClub||!lineupSeason){setLocalError('Select a club and season.');return}
  const slots=LINEUP_FORMATIONS[lineupFormation]||[];
  const assignments=slots.map(([slot,label])=>({player_id:Number(lineupSelections[slot]),slot,position_label:label}));
  if(assignments.length!==11||assignments.some(p=>!p.player_id||!Number.isInteger(p.player_id))){
   setLocalError('Select an approved player for all 11 positions before saving.');
   return;
  }
  if(new Set(assignments.map(p=>p.player_id)).size!==11){
   setLocalError('A player can only be selected once in the starting XI.');
   return;
  }
  setLineupSaving(true);
  setLocalError('');
  setNotice('');
  try{
   const saved=await request(`/clubs/${lineupClub}/lineup`,{method:'PUT',body:JSON.stringify({season:lineupSeason,formation:lineupFormation,players:assignments})});
   setNotice(saved.message||'Preferred starting XI saved successfully.');
   await loadLineup(lineupClub,lineupSeason);
  }catch(e){setLocalError(e.message)}
  finally{setLineupSaving(false)}
 };
 const eventSelectedMatch=items.matches.find(m=>String(m.id)===String(eventMatch));
 const eventTeams=eventSelectedMatch?items.clubs.filter(c=>[eventSelectedMatch.home_club_id,eventSelectedMatch.away_club_id].some(id=>Number(id)===Number(c.id))):[];
 const eventCompetition=eventSelectedMatch?items.competitions.find(c=>Number(c.id)===Number(eventSelectedMatch.competition_id)):null;
 const eventPlayers=eventSelectedMatch&&eventDraft.club_id?registrations.filter(r=>r.status==='Approved'&&Number(r.club_id)===Number(eventDraft.club_id)&&String(r.season)===String(eventCompetition?.season)).map(r=>items.players.find(p=>Number(p.id)===Number(r.player_id))).filter(Boolean):[];
 const approvedLineupRegistrations=registrations.filter(r=>r.status==='Approved'&&String(r.club_id)===String(lineupClub)&&String(r.season)===String(lineupSeason));
 const eligibleLineupPlayers=approvedLineupRegistrations.map(r=>({...items.players.find(p=>Number(p.id)===Number(r.player_id)),registration:r})).filter(p=>p.id);
 const lineupSeasons=[...new Set(registrations.filter(r=>r.status==='Approved'&&String(r.club_id)===String(lineupClub)).map(r=>r.season))].sort().reverse();
 const visibleRegistrations=registrations.filter(r=>regFilter==='All'||r.status===regFilter);
 const rows=items[{Overview:'competitions',Competitions:'competitions',Clubs:'clubs',Squads:'players',Fixtures:'matches',News:'news'}[tab]]||[];
 const title=editing?`${editing.id?'Edit':'Add'} ${editing.kind}`:'';
 const field=(label,key,type='text',opts=null)=> <label className="admin-field"><span>{label}</span>{opts?<select value={draft[key]??''} onChange={e=>setDraft({...draft,[key]:e.target.value})}>{opts.map(o=><option value={o.value}>{o.label}</option>)}</select>:type==='textarea'?<textarea value={draft[key]??''} onChange={e=>setDraft({...draft,[key]:e.target.value})}/>:<input type={type} value={draft[key]??''} onChange={e=>setDraft({...draft,[key]:e.target.value})}/>}</label>;
 const editForm=editing&&<form className="admin-form wide" onSubmit={submit}><div className="admin-form-head"><h3>{title}</h3><button type="button" className="text-btn" onClick={()=>setEditing(null)}>Cancel</button></div>
 {editing.kind==='competition'&&<><div className="form-pair">{field('Competition name','name')}{field('Category','category','text',[{value:'Men',label:'Men'},{value:'Women',label:'Women'},{value:'Youth',label:'Youth'}])}</div><div className="form-pair">{field('Level','level','text',['Regional','County','Sub-County','Youth'].map(x=>({value:x,label:x})))}{field('Zone / sub-county','zone')}</div><div className="form-pair">{field('Season','season')}{field('Status','status','text',['Setup','Active','Completed','Archived'].map(x=>({value:x,label:x})))}</div>{field('Description','description','textarea')}</>}
 {editing.kind==='club'&&<><div className="form-pair">{field('Club name','name')}{field('Nickname','nickname')}</div><div className="form-pair">{field('Home ground','home_ground')}{field('Sub-county / area','sub_county')}</div>{field('Club description','description','textarea')}<label className="admin-field"><span>Club badge (PNG, JPG, WEBP or SVG; max 3 MB)</span><input type="file" accept="image/png,image/jpeg,image/webp,image/svg+xml" onChange={e=>setBadge(e.target.files?.[0]||null)}/></label><label className="check"><input type="checkbox" checked={!!draft.verified} onChange={e=>setDraft({...draft,verified:e.target.checked})}/> Verified club</label></>}
 {editing.kind==='player'&&<><div className="form-pair">{field('Player full name','full_name')}{editing.id?<label className="admin-field"><span>Registered club</span><input value={items.clubs.find(c=>c.id===draft.club_id)?.name||'Managed through registration'} disabled /></label>:field('Club','club_id','text',items.clubs.map(c=>({value:String(c.id),label:c.name})))}</div><div className="form-pair"><label className="admin-field"><span>Shirt number</span><input type="number" min="1" max="99" step="1" value={draft.shirt_number??''} onChange={e=>setDraft({...draft,shirt_number:e.target.value})}/></label>{field('Position','position','text',['Goalkeeper','Defender','Midfielder','Forward','Unspecified'].map(x=>({value:x,label:x})))}</div>{editing.id?<p className="admin-hint">Club, season and registration status are controlled through the Registrations workflow.</p>:field('Season','season')}</>}
 {editing.kind==='match'&&<><div className="form-pair"><label className="admin-field"><span>Competition</span><select required value={draft.competition_id??''} onChange={e=>setDraft({...draft,competition_id:e.target.value,home_club_id:'',away_club_id:''})}><option value="">Select competition</option>{items.competitions.map(c=><option key={c.id} value={String(c.id)}>{c.name} ? {c.zone}</option>)}</select></label>{field('Kick-off','kickoff','datetime-local')}</div><div className="form-pair"><label className="admin-field"><span>Home club</span><select required value={draft.home_club_id??''} disabled={!draft.competition_id||fixtureEntriesLoading||fixtureEntries.length===0} onChange={e=>setDraft({...draft,home_club_id:e.target.value,away_club_id:''})}><option value="">{fixtureEntriesLoading?'Loading eligible clubs...':fixtureEntries.length?'Select home club':'No clubs entered in this competition'}</option>{fixtureEntries.filter(c=>!fixtureHasGroups||(c.group_id!==null&&c.group_id!==undefined)).map(c=><option key={c.id} value={String(c.id)}>{c.name}{c.group_name?` ? ${c.group_name}`:''}</option>)}</select></label><label className="admin-field"><span>Away club</span><select required value={draft.away_club_id??''} disabled={!draft.home_club_id||fixtureEntriesLoading} onChange={e=>setDraft({...draft,away_club_id:e.target.value})}><option value="">{!draft.home_club_id?'Select home club first':fixtureEntriesLoading?'Loading eligible clubs...':'Select away club'}</option>{fixtureEntries.filter(c=>Number(c.id)!==Number(draft.home_club_id)&&(!fixtureHasGroups||(c.group_id!==null&&c.group_id!==undefined&&c.group_id===fixtureEntries.find(x=>Number(x.id)===Number(draft.home_club_id))?.group_id))).map(c=><option key={c.id} value={String(c.id)}>{c.name}{c.group_name?` ? ${c.group_name}`:''}</option>)}</select></label></div>{draft.competition_id&&!fixtureEntriesLoading&&fixtureEntries.length===0&&<p className="admin-hint">No clubs have been entered into this competition yet. Add clubs in the Entries tab first.</p>}{draft.competition_id&&!fixtureEntriesLoading&&fixtureHasGroups&&<p className="admin-hint">Group-stage fixtures can only be created between clubs assigned to the same group.</p>}<div className="form-pair">{field('Venue','venue')}{field('Round','round_name')}</div><div className="form-pair">{field('Home score','home_score','number')}{field('Away score','away_score','number')}</div>{field('Match status','status','text',['Scheduled','Live','Half-time','Played','Postponed','Abandoned'].map(x=>({value:x,label:x})))}{field('Notes','notes','textarea')}</>}
 {editing.kind==='news'&&<>{field('Headline','title')}{field('Category','category','text',['Announcement','Match report','Club news','Disciplinary'].map(x=>({value:x,label:x})))}{field('Article','body','textarea')}<label className="check"><input type="checkbox" checked={!!draft.published} onChange={e=>setDraft({...draft,published:e.target.checked})}/> Publish immediately</label></>}
 <button className="btn green">{editing.id?'Save changes':'Create record'}</button></form>;
 const listTable=(kind,arr)=> <div className="admin-records">{arr.map(x=><div className="admin-record" key={x.id}><div className="admin-record-main">{kind==='club'&&<span className="mini-badge">{x.badge_url?<img src={x.badge_url.startsWith('http')?x.badge_url:`${API.replace('/api','')}${x.badge_url}`}/>:<Shield size={18}/>}</span>}<div><b>{kind==='competition'?`${x.name} · ${x.zone}`:kind==='club'?x.name:kind==='player'?x.full_name:kind==='match'?`${x.home} v ${x.away}`:x.title}</b><small>{kind==='competition'?`${x.category} · ${x.level} · ${x.season}`:kind==='club'?`${x.home_ground} · ${x.verified?'Verified':'Unverified'}`:kind==='player'?`${items.clubs.find(c=>c.id===x.club_id)?.name||'Club'} · Shirt ${x.shirt_number??'—'} · ${x.position}`:kind==='match'?`${x.kickoff} · ${x.status} · ${x.home_score??'–'} : ${x.away_score??'–'}`:`${x.category} · ${x.published?'Published':'Draft'}`}</small></div></div><div className="record-actions"><button className="btn small-action" onClick={()=>startEdit(kind,x)}>Edit</button>{kind!=='player'&&<button className="btn small-action danger-action" onClick={()=>remove(kind,x.id)}>Delete</button>}{kind==='match'&&<button className="btn small-action" onClick={()=>{setEventMatch(String(x.id));setTab('Match Centre')}}>Events</button>}</div></div>)}{!arr.length&&<div className="empty">No records yet. Use the Add button to create the first record.</div>}</div>;
 return <section className="section inner-page"><PageHeader eyebrow="RESTRICTED AREA" title="Football administration" desc="Manage competitions, clubs, squads, fixtures, match events and announcements."/><div className="admin-top"><div className="admin-stats">{[['Competitions',dash?.competitions],['Clubs',dash?.clubs],['Players',dash?.players],['Matches',dash?.matches],['Live',dash?.live]].map(x=><div><b>{x[1]??'—'}</b><span>{x[0]}</span></div>)}</div><button className="btn outline dark-outline" onClick={()=>{localStorage.removeItem('ne_token');setAdmin(false);go('Home')}}><LogOut size={16}/> Sign out</button></div>
 <div className="admin-tabs">{['Overview','Competitions','Entries','Groups','Clubs','Squads','Registrations','Line-ups','Fixtures','Match Centre','News','Roster status'].map(t=><button className={tab===t?'selected':''} onClick={()=>{setTab(t);setEditing(null);setLocalError('')}}>{t}</button>)}</div>
 {notice&&<p className="success-note">{notice}</p>}{localError&&<p className="error"><AlertCircle size={16}/>{localError}</p>}
 {tab==='Roster status'&&<RosterStatusPanel/>}
 {tab==='Overview'&&<div className="admin-grid"><div className="admin-form"><h3>Quick actions</h3><div className="quick-actions">{[['Add competition','competition'],['Register club','club'],['Register player','player'],['Create fixture','match'],['Publish news','news']].map(([label,k])=><button className="btn green" onClick={()=>startEdit(k,null)}>{label}</button>)}</div></div><div className="admin-form"><h3>Competition structure</h3><p className="admin-hint">Men's County and Sub-County are configured as Zones A–D in a fresh database. Confirm the official geographic names and allocations before publishing.</p><p><b>{items.competitions.length}</b> competitions · <b>{items.clubs.length}</b> clubs · <b>{items.players.length}</b> registered players.</p></div><div className="admin-form wide"><h3>Recent fixtures and results</h3>{listTable('match',items.matches.slice(0,8))}</div></div>}
 {tab==='Entries'&&<div className="admin-grid"><form className="admin-form" onSubmit={addEntry}><h3>Assign club to competition</h3><label className="admin-field"><span>Competition</span><select required value={entryCompetition} onChange={e=>{setEntryCompetition(e.target.value);loadEntries(e.target.value)}}><option value="">Select competition</option>{items.competitions.map(c=><option value={c.id}>{c.name} · {c.zone} · {c.season}</option>)}</select></label><label className="admin-field"><span>Club</span><select required value={entryClub} onChange={e=>setEntryClub(e.target.value)}><option value="">Select club</option>{items.clubs.filter(c=>!entries.some(x=>x.id===c.id)).map(c=><option value={c.id}>{c.name}</option>)}</select></label><button className="btn green" disabled={!entryCompetition||!entryClub}>Add club to competition</button></form><div className="admin-form"><h3>Registered clubs in this competition</h3>{entries.map(c=><div className="admin-record"><b>{c.name}</b><button type="button" className="btn small-action danger-action" onClick={()=>removeEntry(c.id)}>Remove</button></div>)}{!entries.length&&<p className="admin-hint">Select a competition to view its registered clubs.</p>}</div></div>}
 {['Competitions','Clubs','Squads','Fixtures','News'].includes(tab)&&<><div className="admin-list-head"><h3>{tab}</h3><button className="btn green" onClick={()=>startEdit(({Competitions:'competition',Clubs:'club',Squads:'player',Fixtures:'match',News:'news'})[tab],null)}><Plus size={15}/> Add {tab==='Squads'?'player':tab.slice(0,-1).toLowerCase()}</button></div>{listTable(({Competitions:'competition',Clubs:'club',Squads:'player',Fixtures:'match',News:'news'})[tab],rows)}</>}
 {tab==='Groups'&&<div className="admin-grid">
  <form className="admin-form" onSubmit={createGroup}>
   <h3>Competition groups</h3>
   <p className="admin-hint">Create groups within a competition. Existing clubs are not assigned automatically.</p>
   <label className="admin-field"><span>Competition</span>
    <select required value={groupCompetition} onChange={e=>{setGroupCompetition(e.target.value);setGroups([]);setGroupEntries([]);setNotice('');setLocalError('');loadGroups(e.target.value)}}>
     <option value="">Select competition</option>
     {items.competitions.map(c=><option key={c.id} value={c.id}>{c.name} · {c.zone} · {c.season}</option>)}
    </select>
   </label>
   <label className="admin-field"><span>Group name</span>
    <input value={groupName} maxLength="80" onChange={e=>setGroupName(e.target.value)} placeholder="e.g. Group A"/>
   </label>
   <label className="admin-field"><span>Display order</span>
    <input type="number" min="0" step="1" value={groupSortOrder} onChange={e=>setGroupSortOrder(e.target.value)}/>
   </label>
   <button className="btn green" disabled={!groupCompetition||!groupName.trim()}>Create group</button>
   <div className="admin-records">
    <h3>Existing groups</h3>
    {groups.map(g=><div className="admin-record" key={g.id}>
     <div className="admin-record-main"><div><b>{g.name}</b><small>Display order: {g.sort_order}</small></div></div>
     <button type="button" className="btn small-action danger-action" onClick={()=>deleteGroup(g)}>Delete</button>
    </div>)}
    {groupCompetition&&!groups.length&&<p className="admin-hint">No groups have been created for this competition.</p>}
    {!groupCompetition&&<p className="admin-hint">Select a competition to manage its groups.</p>}
   </div>
  </form>
  <div className="admin-form">
   <h3>Assign clubs to groups</h3>
   <p className="admin-hint">Select a group for each registered club. Choose Unassigned to remove a club from its current group.</p>
   {groupEntries.map(c=><div className="admin-record" key={c.id}>
    <div className="admin-record-main"><div><b>{c.name}</b><small>{c.group_name||'Currently unassigned'}</small></div></div>
    <label className="admin-field">
     <span>Group</span>
     <select value={c.group_id??''} disabled={!groupCompetition} onChange={e=>assignGroup(c.id,e.target.value)}>
      <option value="">Unassigned</option>
      {groups.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}
     </select>
    </label>
   </div>)}
   {groupCompetition&&!groupEntries.length&&<p className="admin-hint">No clubs are registered in this competition. Add clubs through the Entries tab first.</p>}
   {!groupCompetition&&<p className="admin-hint">Select a competition to view its registered clubs.</p>}
  </div>
 </div>}
 {tab==='Registrations'&&<div className="registration-layout">
  <form className="admin-form wide" onSubmit={submitTransfer}>
   <h3>Submit player transfer</h3>
   <p className="admin-hint">A transfer remains pending until an administrator approves it. The player's current club is retained until approval.</p>
   <div className="form-pair">
    <label className="admin-field"><span>Player</span><select required value={transferDraft.player_id} onChange={e=>setTransferDraft({...transferDraft,player_id:e.target.value,new_club_id:''})}><option value="">Select active player</option>{items.players.filter(p=>p.registration_status==='Active').map(p=><option key={p.id} value={p.id}>{p.full_name} — {items.clubs.find(c=>c.id===p.club_id)?.name||'Current club'}</option>)}</select></label>
    <label className="admin-field"><span>Destination club</span><select required value={transferDraft.new_club_id} onChange={e=>setTransferDraft({...transferDraft,new_club_id:e.target.value})}><option value="">Select destination club</option>{items.clubs.filter(c=>{const p=items.players.find(x=>String(x.id)===String(transferDraft.player_id));return !p||c.id!==p.club_id}).map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
   </div>
   <div className="form-pair">
    <label className="admin-field"><span>New shirt number (optional)</span><input type="number" min="1" max="99" step="1" value={transferDraft.shirt_number} onChange={e=>setTransferDraft({...transferDraft,shirt_number:e.target.value})}/></label>
    <label className="admin-field"><span>Notes (optional)</span><input value={transferDraft.notes} maxLength="1000" onChange={e=>setTransferDraft({...transferDraft,notes:e.target.value})} placeholder="Transfer details"/></label>
   </div>
   <button className="btn green" disabled={!items.players.some(p=>String(p.id)===String(transferDraft.player_id)&&p.registration_status==='Active')||!transferDraft.new_club_id}>Submit transfer request</button>
  </form>
  <div className="registration-toolbar">
   <div><h3>Player registration records</h3><p className="admin-hint">{registrations.length} registration records in the system.</p></div>
   <label className="admin-field"><span>Filter records</span><select value={regFilter} onChange={e=>setRegFilter(e.target.value)}>{['Pending','Approved','Rejected','Released','All'].map(x=><option key={x} value={x}>{x}</option>)}</select></label>
  </div>
  <div className="admin-records">
   {visibleRegistrations.map(r=>{
    const player=items.players.find(p=>p.id===r.player_id);
    const club=items.clubs.find(c=>c.id===r.club_id);
    const previous=items.clubs.find(c=>c.id===r.transfer_from_club_id);
    return <div className="admin-record registration-record" key={r.id}>
     <div className="admin-record-main"><div>
      <b>{player?.full_name||`Player ID ${r.player_id}`}</b>
      <small>{club?.name||`Club ID ${r.club_id}`} · Season {r.season} · Shirt #{r.shirt_number??'—'}</small>
      <small>{previous?`Transfer from ${previous.name} · `:''}{r.registration_date?`Submitted ${new Date(r.registration_date).toLocaleDateString('en-KE')}`:'Submission date not recorded'}</small>
      {r.notes&&<small>Notes: {r.notes}</small>}
     </div></div>
     <div className="registration-actions">
      <span className={`registration-status status-${r.status.toLowerCase()}`}>{r.status}</span>
      {r.status==='Pending'&&<><button type="button" className="btn small-action" onClick={()=>registrationAction(r.id,'approve')}>Approve</button><button type="button" className="btn small-action danger-action" onClick={()=>registrationAction(r.id,'reject')}>Reject</button></>}
      {r.status==='Approved'&&<button type="button" className="btn small-action danger-action" onClick={()=>registrationAction(r.id,'release')}>Release</button>}
     </div>
    </div>
   })}
   {!visibleRegistrations.length&&<div className="empty">No {regFilter==='All'?'':regFilter.toLowerCase()} registration records found.</div>}
  </div>
 </div>}
 {tab==='Line-ups'&&<div className="lineup-admin-layout">
  <form className="admin-form wide" onSubmit={saveLineup}>
   <h3>Preferred starting XI</h3>
   <p className="admin-hint">Choose the club's preferred team for the selected season. Only players with approved registrations for that club and season are available. This is the club's published preferred XI, not a match-day team sheet.</p>
   <div className="form-pair">
    <label className="admin-field"><span>Club</span>
     <select required value={lineupClub} onChange={e=>{const id=e.target.value;setLineupClub(id);setLineupSelections({});setLineupSeason('2026/27');setNotice('');setLocalError('');loadLineup(id,'2026/27');}}>
      <option value="">Select club</option>
      {items.clubs.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}
     </select>
    </label>
    <label className="admin-field"><span>Season</span>
     <select required value={lineupSeason} disabled={!lineupClub} onChange={e=>{const season=e.target.value;setLineupSeason(season);setLineupSelections({});setNotice('');setLocalError('');loadLineup(lineupClub,season);}}>
      {[...new Set(['2026/27',...lineupSeasons])].sort().reverse().map(s=><option key={s} value={s}>{s}</option>)}
     </select>
    </label>
   </div>
   <div className="form-pair">
    <label className="admin-field"><span>Formation</span>
     <select value={lineupFormation} onChange={e=>{setLineupFormation(e.target.value);setLineupSelections({});}}>
      {Object.keys(LINEUP_FORMATIONS).map(f=><option key={f} value={f}>{f}</option>)}
     </select>
    </label>
    <div className="admin-field"><span>Selected players</span><div className="lineup-selection-count">{Object.values(lineupSelections).filter(Boolean).length} of 11 selected</div></div>
   </div>
   {!lineupClub&&<p className="admin-hint">Select a club to load its approved players and existing preferred XI.</p>}
   {lineupClub&&<div className="lineup-slot-grid">
    {LINEUP_FORMATIONS[lineupFormation].map(([slot,label])=>{
     const used=Object.entries(lineupSelections).filter(([other,value])=>other!==slot&&value).map(([,value])=>String(value));
     return <label className="admin-field lineup-slot" key={slot}>
      <span><b>{slot}</b> · {label}</span>
      <select value={lineupSelections[slot]||''} disabled={lineupLoading} onChange={e=>setLineupSelections(current=>({...current,[slot]:e.target.value}))}>
       <option value="">Select player</option>
       {eligibleLineupPlayers.filter(p=>!used.includes(String(p.id))||String(p.id)===String(lineupSelections[slot])).map(p=><option key={p.id} value={p.id}>{p.full_name}{p.registration.shirt_number!=null?` · Shirt ${p.registration.shirt_number}`:''}</option>)}
      </select>
     </label>
    })}
   </div>}
   {lineupClub&&eligibleLineupPlayers.length<11&&<p className="admin-hint">There are currently {eligibleLineupPlayers.length} approved players for this club and season. At least 11 are required to publish a complete starting XI.</p>}
   {lineupLoading&&<p className="admin-hint">Loading saved preferred XI…</p>}
   <div className="lineup-admin-actions">
    <button type="button" className="btn outline" disabled={!lineupClub||lineupLoading} onClick={()=>loadLineup(lineupClub,lineupSeason)}>Reload saved line-up</button>
    <button className="btn green" disabled={!lineupClub||lineupLoading||lineupSaving||eligibleLineupPlayers.length<11||Object.values(lineupSelections).filter(Boolean).length!==11}>{lineupSaving?'Saving…':'Save preferred XI'}</button>
   </div>
  </form>
 </div>}
 {tab==='Match Centre'&&<div className="admin-grid"><form className="admin-form" onSubmit={addEvent}><h3>Record match event</h3><label className="admin-field"><span>Match</span><select required value={eventMatch} onChange={e=>{setEventMatch(e.target.value);setEventDraft(d=>({...d,club_id:'',player_id:''}))}}><option value="">Select match</option>{items.matches.map(m=><option key={m.id} value={m.id}>{m.home} v {m.away} · {m.status}</option>)}</select></label><label className="admin-field"><span>Minute</span><input type="number" min="0" value={eventDraft.minute} onChange={e=>setEventDraft({...eventDraft,minute:e.target.value})}/></label><label className="admin-field"><span>Event type</span><select value={eventDraft.event_type} onChange={e=>setEventDraft({...eventDraft,event_type:e.target.value})}>{['Goal','Own goal','Yellow card','Red card','Substitution','Penalty missed','Half-time','Full-time','Note'].map(x=><option>{x}</option>)}</select></label><label className="admin-field"><span>Team</span><select disabled={!eventSelectedMatch} value={eventDraft.club_id} onChange={e=>setEventDraft(d=>({...d,club_id:e.target.value,player_id:''}))}><option value="">{eventSelectedMatch?'Select team':'Select a match first'}</option>{eventTeams.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label><label className="admin-field"><span>Player (optional)</span><select disabled={!eventDraft.club_id} value={eventDraft.player_id} onChange={e=>setEventDraft(d=>({...d,player_id:e.target.value}))}><option value="">{!eventDraft.club_id?'Select a team first':eventPlayers.length?'Select player (optional)':'No approved players registered'}</option>{eventPlayers.map(p=><option key={p.id} value={p.id}>{p.full_name}</option>)}</select></label><button className="btn green">Record event & broadcast</button></form><div className="admin-form"><h3>How live updates work</h3><p className="admin-hint">Recording a goal updates the match score and broadcasts an event to connected website clients. Half-time and full-time events update the match status. Public clients refresh match data when they receive a live event.</p><p>Only record events confirmed by an authorised match official.</p></div></div>}
 {editForm}<p className="admin-hint">All records are stored in the project database. Keep verified and unverified information clearly distinguished. Back up your database and uploads folder before production deployment.</p></section>
}

function AdminLogin({signIn,login,setLogin,error}){return <section className="section inner-page login-page"><div className="login-card"><div className="comp-icon"><LockKeyhole/></div><div className="eyebrow">OFFICIALS ONLY</div><h2>Administrator sign in</h2><p>Access the Nairobi East Football management portal.</p><form onSubmit={signIn}><input type="email" required placeholder="Email address" value={login.email} onChange={e=>setLogin({...login,email:e.target.value})}/><input type="password" required placeholder="Password" value={login.password} onChange={e=>setLogin({...login,password:e.target.value})}/><button className="btn green">Sign in <ArrowUpRight size={16}/></button></form>{error&&<p className="error">{error}</p>}<small>Initial credentials are configured by the deployment administrator. Change the default password before public deployment.</small></div></section>}

function App(){const[page,setPage]=useState('Home'),[mobile,setMobile]=useState(false),[comps,setComps]=useState(fallbackComps),[clubs,setClubs]=useState([]),[players,setPlayers]=useState([]),[matches,setMatches]=useState([]),[news,setNews]=useState([]),[selected,setSelected]=useState(1),[selectedClub,setSelectedClub]=useState(null),[standings,setStandings]=useState(null),[search,setSearch]=useState(''),[admin,setAdmin]=useState(!!localStorage.getItem('ne_token')),[login,setLogin]=useState({email:'',password:''}),[error,setError]=useState(''),[dash,setDash]=useState(null),[form,setForm]=useState({});
const load=async()=>{try{const[c,b,p,m,n]=await Promise.all([request('/competitions'),request('/clubs'),request('/players'),request('/matches'),request('/news')]);setComps(c.length?c:fallbackComps);setClubs(b);setPlayers(p);setMatches(m);setNews(n)}catch(e){console.warn(e)}};useEffect(()=>{load();const timer=setInterval(load,15000);let socket;try{const wsBase=API.replace(/^http/,'ws').replace(/\/api$/,'');socket=new WebSocket(wsBase+'/ws/live');socket.onmessage=()=>load()}catch(e){console.warn('Live connection unavailable',e)}return()=>{clearInterval(timer);if(socket)socket.close()}},[]);useEffect(()=>{if(comps.length&&!comps.some(c=>c.id===selected))setSelected(comps[0].id)},[comps]);useEffect(()=>{if(selected)request(`/standings/${selected}`).then(setStandings).catch(()=>setStandings(null))},[selected,matches,comps]);
const activeComp=comps.find(c=>c.id===selected);const filteredClubs=clubs.filter(c=>c.name.toLowerCase().includes(search.toLowerCase()));const upcoming=matches.filter(m=>m.status==='Scheduled').sort((a,b)=>new Date(a.kickoff)-new Date(b.kickoff));const recent=matches.filter(m=>m.status==='Played').sort((a,b)=>new Date(b.kickoff)-new Date(a.kickoff));
const nav=[['Home',Shield],['Fixtures',CalendarDays],['Results',Clock3],['Tables',Trophy],['Competitions',ChartNoAxesCombined],['Clubs',Users],['Statistics',ChartNoAxesCombined],['News',Newspaper],['Grounds',MapPin]];
function go(p){setPage(p);setMobile(false);setError('');if(p==='Admin'&&admin)request('/dashboard').then(setDash).catch(()=>{});}
async function signIn(e){e.preventDefault();try{const d=await request('/auth/login',{method:'POST',body:JSON.stringify(login)});localStorage.setItem('ne_token',d.access_token);setAdmin(true);setError('');go('Admin');request('/dashboard').then(setDash)}catch(e){setError(e.message)}}
async function save(kind,e){e.preventDefault();const path=kind==='club'?'/clubs':kind==='match'?'/matches':kind==='competition'?'/competitions':'/news';try{await request(path,{method:'POST',body:JSON.stringify(form)});setForm({});await load();if(kind==='match')setPage('Admin');}catch(e){setError(e.message)}}
const date=(d)=>new Date(d).toLocaleDateString('en-KE',{weekday:'short',day:'numeric',month:'short'});const time=(d)=>new Date(d).toLocaleTimeString('en-KE',{hour:'2-digit',minute:'2-digit'});
function MatchCard({m}){return <div className="match-card"><div className="match-meta"><span>{m.competition} · {m.zone}</span><span>{date(m.kickoff)} · {time(m.kickoff)}</span></div><div className="match-teams"><b>{m.home}</b><strong>{m.home_score!==null&&m.home_score!==undefined?`${m.home_score} – ${m.away_score}`:'VS'}</strong><b>{m.away}</b></div><div className="match-venue"><MapPin size={13}/>{m.venue||'Venue TBC'}<span className={`status ${m.status==='Live'?'live-status':''}`}>{m.status==='Live'?'● LIVE':m.status}</span></div></div>}
function Table({rows=[]}){return <div className="table-wrap"><table><thead><tr><th>#</th><th>Club</th><th>P</th><th>W</th><th>D</th><th>L</th><th>GD</th><th>Pts</th></tr></thead><tbody>{rows.map(r=><tr key={r.club_id}><td>{r.position}</td><td className="club-cell">{r.club}</td><td>{r.played}</td><td>{r.won}</td><td>{r.drawn}</td><td>{r.lost}</td><td>{r.gd>0?`+${r.gd}`:r.gd}</td><td><b>{r.points}</b></td></tr>)}</tbody></table>{!rows.length&&<div className="empty">Standings will appear once clubs are registered and results have been entered.</div>}</div>}
function Home(){return <><section className="hero"><div className="hero-copy"><div className="eyebrow light">THE HOME OF GRASSROOTS FOOTBALL</div><h1>Every match.<br/><em>Every community.</em><br/>One home.</h1><p>Follow the clubs, competitions and stories shaping football across Nairobi East.</p><div className="hero-actions"><button className="btn gold" onClick={()=>go('Fixtures')}>Explore fixtures <ArrowUpRight size={17}/></button><button className="btn outline" onClick={()=>go('Tables')}>League tables</button></div><div className="hero-foot"><span><span className="live-dot"/> 2026/27 SEASON HUB</span><span>NAIROBI · KENYA</span></div></div><div className="hero-art"><div className="pitch-lines"><div className="pitch-circle"/><div className="pitch-box left"/><div className="pitch-box right"/></div><div className="hero-stamp">NE<br/><small>FOOTBALL</small></div><div className="hero-caption">BUILT FOR THE GAME<br/>AT THE HEART OF OUR ESTATES.</div></div></section><section className="stats-strip"><div><strong>{comps.length.toString().padStart(2,'0')}</strong><span>Competition categories</span></div><div><strong>{clubs.length.toString().padStart(2,'0')}</strong><span>Clubs listed</span></div><div><strong>{upcoming.length.toString().padStart(2,'0')}</strong><span>Upcoming fixtures</span></div><div><strong>{recent.length.toString().padStart(2,'0')}</strong><span>Results recorded</span></div></section><section className="section"><div className="section-top"><div><div className="eyebrow">THE MATCHDAY HUB</div><h2>Fixtures & results</h2></div><button className="text-btn" onClick={()=>go('Fixtures')}>All fixtures <ArrowUpRight size={16}/></button></div><div className="two-col"><div><div className="subhead">UP NEXT</div>{upcoming.slice(0,3).map(m=><MatchCard m={m} key={m.id}/>)}{!upcoming.length&&<div className="empty">No confirmed upcoming fixtures yet. Check back when the league releases its schedule.</div>}</div><div><div className="subhead">LATEST SCORES</div>{recent.slice(0,3).map(m=><MatchCard m={m} key={m.id}/>)}{!recent.length&&<div className="empty">No results have been published yet.</div>}</div></div></section><section className="section dark-section"><div className="section-top"><div><div className="eyebrow light">THE COMPETITIONS</div><h2>One branch. Many pathways.</h2></div><button className="text-btn light-btn" onClick={()=>go('Competitions')}>View competitions <ArrowUpRight size={16}/></button></div><div className="comp-grid">{comps.slice(0,6).map(c=><button className="comp-tile" key={c.id} onClick={()=>{setSelected(c.id);go('Tables')}}><span>{c.level} · {c.zone}</span><b>{c.name}</b><small>{c.category} football <ChevronRight size={15}/></small></button>)}</div></section><section className="section"><div className="section-top"><div><div className="eyebrow">FROM AROUND THE BRANCH</div><h2>Latest news</h2></div><button className="text-btn" onClick={()=>go('News')}>All news <ArrowUpRight size={16}/></button></div><div className="news-grid">{news.slice(0,3).map(n=><article className="news-card" key={n.id}><span>{n.category}</span><h3>{n.title}</h3><p>{n.body}</p><small>{date(n.created_at)}</small></article>)}{!news.length&&<div className="empty">Official announcements and match reports will appear here.</div>}</div></section></>}
function CompetitionSelect(){return <select value={selected||''} onChange={e=>setSelected(Number(e.target.value))}>{comps.map(c=><option value={c.id} key={c.id}>{c.name} · {c.zone} · {c.season}</option>)}</select>}
function Fixtures(){const list=[...matches.filter(m=>m.status==='Live'||m.status==='Half-time'),...upcoming].filter(m=>!selected||m.competition_id===selected).sort((a,b)=>new Date(a.kickoff)-new Date(b.kickoff));return <section className="section inner-page"><PageHeader eyebrow="MATCH CENTRE" title="Fixtures" desc="Find the next matchday, check kick-off times and locate the grounds."/><div className="filter-row"><CompetitionSelect/><span>{list.length} scheduled matches</span></div><div className="match-list">{list.map(m=><MatchCard m={m} key={m.id}/>)}</div>{!list.length&&<div className="empty large">No confirmed fixtures for this competition yet. Fixtures will appear here once entered and published by the league administrator.</div>}</section>}
function Results(){const list=recent.filter(m=>!selected||m.competition_id===selected);return <section className="section inner-page"><PageHeader eyebrow="MATCH CENTRE" title="Results" desc="Full-time scores from Nairobi East competitions."/><div className="filter-row"><CompetitionSelect/><span>{list.length} recorded results</span></div><div className="match-list">{list.map(m=><MatchCard m={m} key={m.id}/>)}</div>{!list.length&&<div className="empty large">No verified results have been published for this competition.</div>}</section>}
function Tables(){return <section className="section inner-page"><PageHeader eyebrow="THE RACE FOR THE TITLE" title="League tables" desc="Standings are calculated automatically from completed matches entered in the system."/><div className="filter-row"><CompetitionSelect/><span>{activeComp?.season||'Current season'} · {activeComp?.zone}</span></div><div className="table-panel"><div className="table-title"><div><span className="eyebrow">OFFICIAL STANDINGS</span><h2>{activeComp?.name||'Competition'}</h2></div><span className="season-pill">{activeComp?.season}</span></div><Table rows={standings?.standings||[]}/><p className="table-note">Ranking: points, goal difference, goals scored, then club name. Only matches marked as played count.</p></div></section>}
function Competitions(){return <section className="section inner-page"><PageHeader eyebrow="LEAGUES & PATHWAYS" title="Competitions" desc="Explore the men's, women's and youth football pathways. Competition levels and zones must be confirmed by branch officials."/><div className="comp-list">{comps.map(c=><button key={c.id} className="competition-row" onClick={()=>{setSelected(c.id);go('Tables')}}><div className="comp-icon"><Trophy/></div><div><span>{c.level} · {c.zone} · {c.season}</span><h3>{c.name}</h3><small>{c.category} competition</small></div><span className="setup-tag">{c.status}</span><ChevronRight/></button>)}</div></section>}
function Clubs({onSelect,standings,selectedCompetition}){const base=API.replace('/api','');return <section className="section inner-page"><PageHeader eyebrow="THE CLUB DIRECTORY" title="Meet the clubs" desc="Discover the teams representing communities across Nairobi East."/><div className="searchbar"><Search/><input placeholder="Search clubs..." value={search} onChange={e=>setSearch(e.target.value)}/><span>{filteredClubs.length} clubs</span></div><div className="club-grid">{filteredClubs.map(c=><button type="button" className="club-card club-card-expanded club-card-clickable" key={c.id} onClick={()=>onSelect(c.id)} aria-label={`View ${c.name} club profile`}><div className="club-badge">{c.badge_url?<img src={c.badge_url.startsWith('http')?c.badge_url:base+c.badge_url} alt={`${c.name} badge`}/>:<Shield size={27}/>}</div><div className="club-card-content"><h3>{c.name}</h3><p><MapPin size={13}/> {c.home_ground||'Home ground to be confirmed'}</p><div className="club-status-row"><span className="club-status" data-status={c.status||'Unknown'}>{c.status||'Status unavailable'}</span><small>{c.verified?'Verified club':'Awaiting verification'}</small></div><div className="public-club-ranking"><span>{selectedCompetition?.name||"Selected competition"}</span><div><strong>{standings?.standings?.find(r=>Number(r.club_id)===Number(c.id))?.position?`#${standings.standings.find(r=>Number(r.club_id)===Number(c.id)).position}`:"—"}</strong><small>{standings?.standings?.some(r=>Number(r.club_id)===Number(c.id))?"Current league position":"Not ranked in selected competition"}</small></div></div><span className="club-profile-link">View club profile →</span></div></button>)}</div>{!filteredClubs.length&&<div className="empty large">No clubs are listed yet. Club profiles will be added after confirmation by the relevant officials.</div>}</section>}

const LINEUP_PITCH_ROWS = {
 "4-3-3":[["LW","ST","RW"],["LCM","CM","RCM"],["LB","LCB","RCB","RB"],["GK"]],
 "4-4-2":[["LST","RST"],["LM","LCM","RCM","RM"],["LB","LCB","RCB","RB"],["GK"]],
 "4-2-3-1":[["ST"],["LW","CAM","RW"],["LDM","RDM"],["LB","LCB","RCB","RB"],["GK"]],
 "3-5-2":[["LST","RST"],["LWB","LCM","CM","RCM","RWB"],["LCB","CB","RCB"],["GK"]]
};

function PreferredLineup({lineup}){
 const players = lineup?.players || [];
 const valid = lineup?.valid === true && players.length === 11;
 if(!valid){
  return <div className="lineup-unpublished">
   <Shield size={25}/>
   <div><b>Preferred starting XI not yet published</b>
   <span>{lineup?.message || "The club has not published a complete preferred starting XI for this season."}</span></div>
  </div>;
 }
 const rows = LINEUP_PITCH_ROWS[lineup.formation] || LINEUP_PITCH_ROWS["4-3-3"];
 const bySlot = new Map(players.map(player=>[player.slot,player]));
 return <div className="preferred-lineup">
  <div className="lineup-pitch-heading">
   <span>CLUB PREFERRED XI</span><b>{lineup.formation}</b>
  </div>
  <div className="lineup-pitch">
   <div className="pitch-halfway"/>
   <div className="pitch-centre-circle"/>
   <div className="pitch-area pitch-area-top"/>
   <div className="pitch-area pitch-area-bottom"/>
   {rows.map((row,index)=><div className="pitch-player-row" key={`${lineup.formation}-${index}`}>
    {row.map(slot=>{
     const player=bySlot.get(slot);
     if(!player)return null;
     return <div className="pitch-player" key={slot} title={`${player.full_name} · ${player.position_label}`}>
      <span className="pitch-shirt-number">{player.shirt_number??"—"}</span>
      <b>{player.full_name}</b>
      <small>{player.position_label}</small>
     </div>;
    })}
   </div>)}
  </div>
  <div className="lineup-pitch-footer">
   <span>{lineup.players.length} selected players</span>
   <span>Preferred club line-up · {lineup.season}</span>
  </div>
 </div>;
}

function ClubProfile({clubId,onBack}){
const [profile,setProfile]=useState(null),[loading,setLoading]=useState(true),[error,setError]=useState('');
useEffect(()=>{let active=true;setLoading(true);setError('');setProfile(null);request(`/clubs/${clubId}/profile`).then(data=>{if(active)setProfile(data)}).catch(e=>{if(active)setError(e.message||'Unable to load this club profile.')}).finally(()=>{if(active)setLoading(false)});return()=>{active=false}},[clubId]);
if(loading)return <section className="section inner-page"><button className="back-link" onClick={onBack}>← Back to clubs</button><div className="empty large">Loading club profile…</div></section>;
if(error||!profile?.club)return <section className="section inner-page"><button className="back-link" onClick={onBack}>← Back to clubs</button><div className="empty large">{error||'Club profile could not be found.'}</div></section>;
const c=profile.club,base=API.replace('/api','');
const squad=profile.squad||[],competitions=profile.competitions||[],fixtures=profile.fixtures||[],performers=profile.top_performers||[],discipline=profile.disciplinary_records||[];
const lineup=profile.lineup||null;
const validLineup=!!(lineup?.valid&&Array.isArray(lineup.players)&&lineup.players.length===11);
const startingIds=new Set(validLineup?lineup.players.map(p=>Number(p.player_id)):[]);
const remainingSquad=squad.filter(p=>!startingIds.has(Number(p.player_id)));
const displayDate=value=>value?new Date(value).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'}):'Date to be confirmed';
const score=m=>m.home_score!==null&&m.home_score!==undefined&&m.away_score!==null&&m.away_score!==undefined?`${m.home_score} – ${m.away_score}`:'—';
return <section className="section inner-page club-profile-page">
<button className="back-link" onClick={onBack}>← Back to clubs</button>
<div className="club-profile-header">
<div className="club-profile-identity">
<div className="club-profile-badge">{c.badge_url?<img src={c.badge_url.startsWith('http')?c.badge_url:base+c.badge_url} alt={`${c.name} badge`}/>:<Shield size={42}/>}</div>
<div><span className="eyebrow">CLUB PROFILE</span><h1>{c.name}</h1>{c.nickname&&<p>{c.nickname}</p>}<div className="club-status-row"><span className="club-status" data-status={c.status}>{c.status}</span><small>{c.verified?'Verified club':'Awaiting verification'}</small></div></div>
</div>
<div className="club-profile-details"><div><span>HOME GROUND</span><b>{c.home_ground||'To be confirmed'}</b></div><div><span>AREA</span><b>{c.sub_county||'Nairobi East'}</b></div><div><span>REGISTERED PLAYERS</span><b>{squad.length}</b></div><div><span>COMPETITIONS</span><b>{competitions.length}</b></div></div>
{c.description&&<p className="club-description">{c.description}</p>}
</div>

<div className="club-profile-section">
<div className="section-heading"><div><span className="eyebrow">THE TEAM</span><h2>Preferred starting XI</h2></div><span>{validLineup?11:0} of 11 selected</span></div>
<PreferredLineup lineup={lineup}/>
</div>

<div className="club-profile-section">
<div className="section-heading"><div><span className="eyebrow">THE SQUAD</span><h2>Remaining registered players</h2></div><span>{remainingSquad.length} players</span></div>
{!remainingSquad.length?<div className="empty">{squad.length?"All currently published squad members are in the preferred XI.":"No approved player registrations are currently published for this club."}</div>:<div className="table-wrap"><table><thead><tr><th>Player</th><th>Shirt no.</th><th>Position</th><th>Season</th></tr></thead><tbody>{remainingSquad.map(p=><tr key={p.registration_id}><td className="club-cell">{p.full_name}</td><td>{p.shirt_number??'—'}</td><td>{p.position||'Unspecified'}</td><td>{p.season}</td></tr>)}</tbody></table></div>}
</div>

<div className="club-profile-section">
<div className="section-heading"><div><span className="eyebrow">LEAGUE PARTICIPATION</span><h2>Competitions</h2></div></div>
{!competitions.length?<div className="empty">This club has no published competition entries.</div>:<div className="club-competition-grid">{competitions.map(comp=><article className="club-competition-card" key={comp.competition_id}><span>{comp.level} · {comp.zone}</span><h3>{comp.name}</h3><p>{comp.season} · {comp.group_name||'Competition-wide'}</p><div className="club-position"><strong>{comp.position?`#${comp.position}`:'—'}</strong><span>{comp.position?'Current position':'Position unavailable'}</span></div>{comp.standings&&<div className="club-competition-stats"><span>{comp.standings.points} pts</span><span>{comp.standings.played} played</span><span>{comp.standings.won} W</span><span>{comp.standings.drawn} D</span><span>{comp.standings.lost} L</span><span>{comp.standings.goal_difference>0?'+':''}{comp.standings.goal_difference} GD</span></div>}<small>{comp.registered_clubs} clubs in this table</small></article>)}</div>}
</div>

<div className="club-profile-section">
<div className="section-heading"><div><span className="eyebrow">MATCH CENTRE</span><h2>Fixtures and results</h2></div><span>{fixtures.length} matches</span></div>
{!fixtures.length?<div className="empty">No fixtures or results have been published for this club.</div>:<div className="club-fixture-list">{fixtures.map(m=><article className="club-fixture-card" key={m.match_id}><div className="club-fixture-meta"><span>{m.competition||'Competition'}</span><span>{m.round_name||'Match'}</span><span>{displayDate(m.kickoff)}</span></div><div className="club-fixture-teams"><b className={m.is_home?'club-fixture-current':''}>{m.home_club||'Home club'}</b><strong>{score(m)}</strong><b className={!m.is_home?'club-fixture-current':''}>{m.away_club||'Away club'}</b></div><div className="club-fixture-footer"><span>{m.venue||'Venue to be confirmed'}</span><span className="setup-tag">{m.status}</span></div></article>)}</div>}
</div>

<div className="club-profile-section">
<div className="section-heading"><div><span className="eyebrow">PLAYER PERFORMANCE</span><h2>Top performers</h2></div></div>
{!performers.length?<div className="empty">Player statistics will appear when eligible match events have been recorded.</div>:<div className="table-wrap"><table><thead><tr><th>Player</th><th>Position</th><th>Goals</th><th>Assists</th><th>Yellow</th><th>Red</th></tr></thead><tbody>{performers.map(p=><tr key={p.player_id}><td className="club-cell">{p.player}</td><td>{p.position}</td><td><b>{p.goals}</b></td><td>{p.assists}</td><td>{p.yellow_cards}</td><td>{p.red_cards}</td></tr>)}</tbody></table></div>}
</div>

<div className="club-profile-section">
<div className="section-heading"><div><span className="eyebrow">OFFICIAL DECISIONS</span><h2>Disciplinary records</h2></div></div>
{!discipline.length?<div className="empty">No disciplinary decisions are recorded for this club.</div>:<div className="club-discipline-list">{discipline.map(d=><article className="club-discipline-card" key={d.id}><div><b>{d.player||'Player not specified'}</b><span>{d.offence}</span></div><strong>{d.sanction}</strong><p>{d.suspension_matches??0} suspension matches · {d.served_matches??0} served · {d.status}</p>{d.decision_notes&&<small>{d.decision_notes}</small>}<small>{displayDate(d.issued_at)}</small></article>)}</div>}
</div>
</section>
}
function PlayerStats(){const [stats,setStats]=useState([]);useEffect(()=>{request('/statistics/players').then(setStats).catch(()=>setStats([]))},[matches,players]);return <section className="section inner-page"><PageHeader eyebrow="PLAYER PERFORMANCE" title="Statistics" desc="Goals and player rankings calculated from recorded match events. Statistics appear when officials record and verify match events."/><div className="table-panel"><div className="table-title"><div><span className="eyebrow">PLAYER RANKINGS</span><h2>Top scorers</h2></div></div><div className="table-wrap"><table><thead><tr><th>#</th><th>Player</th><th>Club</th><th>Goals</th><th>Assists</th><th>Yellow</th><th>Red</th></tr></thead><tbody>{stats.map((s,i)=><tr key={s.player_id}><td>{i+1}</td><td className="club-cell">{s.player}</td><td>{clubs.find(c=>c.id===s.club_id)?.name||'—'}</td><td><b>{s.goals}</b></td><td>{s.assists}</td><td>{s.yellow_cards}</td><td>{s.red_cards}</td></tr>)}</tbody></table>{!stats.length&&<div className="empty">No verified player goal statistics yet. Record goals in the Match Centre to populate this table.</div>}</div></div></section>}
function News(){return <section className="section inner-page"><PageHeader eyebrow="THE LATEST" title="News & announcements" desc="Official updates, match reports and stories from Nairobi East football."/><div className="news-grid">{news.map(n=><article className="news-card" key={n.id}><span>{n.category}</span><h3>{n.title}</h3><p>{n.body}</p><small>{date(n.created_at)}</small></article>)}</div>{!news.length&&<div className="empty large">No announcements have been published yet.</div>}</section>}
function Grounds(){return <section className="section inner-page"><PageHeader eyebrow="FIND THE PITCH" title="Grounds directory" desc="Venue details will be published alongside confirmed fixtures."/><div className="empty large"><MapPin size={30}/> Ground profiles are being prepared. Administrators can add ground names to club profiles and match venues.</div></section>}

const pages={Home:<Home/>,Fixtures:<Fixtures/>,Results:<Results/>,Tables:<Tables/>,Competitions:<Competitions/>,Clubs:<Clubs standings={standings} selectedCompetition={activeComp} onSelect={id=>{setSelectedClub(id);setPage('ClubProfile')}}/>,ClubProfile:selectedClub?<ClubProfile clubId={selectedClub} onBack={()=>setPage('Clubs')}/>:<Clubs standings={standings} selectedCompetition={activeComp} onSelect={id=>{setSelectedClub(id);setPage('ClubProfile')}}/>,Statistics:<PlayerStats/>,News:<News/>,Grounds:<Grounds/>,Admin:admin?<Admin dash={dash} setDash={setDash} load={load} setAdmin={setAdmin} go={go}/>:<AdminLogin signIn={signIn} login={login} setLogin={setLogin} error={error}/>};
return <><header className="topbar"><button className="brand" onClick={()=>go('Home')}><span className="brand-mark"><Shield/></span><span>NAIROBI EAST <b>FOOTBALL</b><small>THE GRASSROOTS GAME</small></span></button><nav>{nav.map(([n,I])=><button className={page===n?'active':''} onClick={()=>go(n)} key={n}>{n}</button>)}</nav><button className="admin-link" onClick={()=>go('Admin')}><LockKeyhole size={15}/> {admin?'Admin':'Officials'}</button><button className="mobile-menu" onClick={()=>setMobile(!mobile)}>{mobile?<X/>:<Menu/>}</button></header>{mobile&&<div className="mobile-nav">{nav.map(([n,I])=><button onClick={()=>go(n)}>{n}</button>)}<button onClick={()=>go('Admin')}>Officials portal</button></div>}<main>{pages[page]||<Home/>}</main><footer><div className="footer-main"><div><div className="brand footer-brand"><span className="brand-mark"><Shield/></span><span>NAIROBI EAST <b>FOOTBALL</b><small>THE GRASSROOTS GAME</small></span></div><p>A digital home for grassroots football across Nairobi East. Fixtures, results, clubs and community stories.</p></div><div><b>EXPLORE</b>{nav.slice(1,6).map(([n])=><button onClick={()=>go(n)}>{n}</button>)}</div><div><b>INFORMATION</b><button onClick={()=>go('News')}>News & announcements</button><button onClick={()=>go('Grounds')}>Grounds directory</button><button onClick={()=>go('Admin')}>Officials portal</button></div></div><div className="footer-bottom"><span>© {new Date().getFullYear()} Nairobi East Football · Independent development project</span><span>Not an official FKF publication unless formally authorised.</span></div></footer></>}

createRoot(document.getElementById('root')).render(<App/>);

