// Isolated one-level width extension; the legacy entry point stays unchanged.
#include "../v10_coalition/kernel.cpp"
#include <numeric>

namespace width {
using namespace v10;
constexpr int ACTORS=20, NM=36, NT=180;
constexpr int TRUST_MEAN=28, ORACLE_SHARE=29, AUTONOMY_SHARE=30, IMITATION_STEPS=31,
 APPROX_USED=32, CONTROL_ERROR=33, SLICE_ERROR=34, ORACLE_ANY=35;
constexpr int GDP_POTENTIAL=24,GDP_CUMULATIVE=25,POWER_LOSS=26,PURGE_LOSS=27;
constexpr int GROUPS=CONTROL_WEIGHT+1, COMP_ENABLED=GROUPS+1;
constexpr double SUPPORT_EPS=1e-12;
struct WidthConfig {
 bool enabled,leader_perfect; double floor,quality,eta,persistence,correlation,selection_rate;
 int exact_limit,samples,coup_orderings,leader_perfect_country;
};
struct Rule { double s,r,se; bool purge; int te,tau,trigger,compensation; };
struct State {
 double c[ACTORS]{},k[ACTORS]{},alignment=0,skill=1,fear=0;
 double trust[ACTORS]{},private_alignment=0,actor_alignment[ACTORS]{},actor_private_alignment[ACTORS]{},returns[ACTORS]{};
 // Persist natural choices, not the current office's forced choice. adopt
 // remains the observed choice for this decision frame and its forecasts.
 bool natural_adopt[ACTORS]{},adopt[ACTORS]{}; double autonomy=0; const WidthConfig* spec=nullptr;
 bool proposal_oracle=true,leader_perfect=false;
 int n=4,leader=0,expiry=-1,donor=0,recipient=1,age=0,turns=0;
 bool active=false,captured=false,capture_ever=false,lag_done=false,duration_ok=true,compensation=true;
};
struct Vote { bool passed=false; int accepted=0; double support=0; };
struct Choice {
 int mode=3,target=-1,coalition=0,accepted=0; bool grant=false,compensated=false;
 double execution=0,support=0,u[ACTORS]{};
};
struct PowerLog { int purge_target=-1; bool purge_success=false,coup=false,vote=false;
 double cost=0,vote_support=0; };

inline Rule rule_from(const double*x) {
 return Rule{x[0],x[2],x[4],bool(x[1]),int(x[3]),int(x[5]),int(x[6]),int(x[7])};
}
inline double threshold(const State&s,const Rule&r) { return s.active?r.se:r.s; }
inline void initialize(State&s,int actors,const double*weights,const double*trust,
 const WidthConfig&spec,double autonomy,int country) {
 s.n=actors;s.spec=&spec;s.autonomy=autonomy;
 s.leader_perfect=spec.leader_perfect&&(spec.leader_perfect_country<0||spec.leader_perfect_country==country);
 for(int i=0;i<s.n;++i){s.c[i]=weights[i];s.trust[i]=trust[i];}
}
inline double entrenched(const State&s) {
 double z=0;for(int i=0;i<s.n;++i)z+=s.c[i]*s.k[i];return z;
}
inline void pivotal(const double*c,int n,int leader,double support,double*out,
 int exact_limit,int samples) {
 std::fill(out,out+n,0.);
 if(n<=exact_limit){
  const int all=1<<n;double sum[64]{};unsigned char value[64]{};
  for(int mask=1;mask<all;++mask){int b=__builtin_ctz((unsigned)mask);
   sum[mask]=sum[mask&(mask-1)]+c[b];
   value[mask]=bool(mask&(1<<leader))&&sum[mask]+SUPPORT_EPS>=support;
  }
  const double fac[7]={1,1,2,6,24,120,720};
  for(int i=0;i<n;++i)for(int mask=0;mask<all;++mask)if(!(mask&(1<<i))){
   int z=__builtin_popcount((unsigned)mask);
   out[i]+=fac[z]*fac[n-z-1]/fac[n]*int(value[mask|(1<<i)]-value[mask]);
  }
  return;
 }
 // Fixed, counterfactual-shared permutations: changing a policy or its state
 // never changes the numerical random tape. Each permutation has one pivot.
 struct PermutationCache { int n=0,samples=0;std::vector<std::array<int,ACTORS>> orders; };
 static thread_local PermutationCache cache;
 if(cache.n!=n||cache.samples!=samples){
  cache.n=n;cache.samples=samples;cache.orders.resize(samples);
  for(int sample=0;sample<samples;++sample){
   auto&order=cache.orders[sample];std::iota(order.begin(),order.begin()+n,0);
   uint64_t key=mix(0x71b0d5f17ULL+uint64_t(sample));
   for(int z=n-1;z>0;--z){key=mix(key);std::swap(order[z],order[key%uint64_t(z+1)]);}
  }
 }
 for(int sample=0;sample<samples;++sample){
  const auto&order=cache.orders[sample];
  double mass=0;bool present=false;
  for(int z=0;z<n;++z){int i=order[z];mass+=c[i];present=present||i==leader;
   if(present&&mass+SUPPORT_EPS>=support){out[i]+=1./samples;break;}}
 }
}
inline Vote endorse_rec(const double*c,int proposer,double required,const int*order,
 int count,int pos,int accepted,const double*u,double eps) {
 if(pos==count){double sum=c[proposer];for(int k=0;k<count;++k)
   if(accepted&(1<<order[k]))sum+=c[order[k]];
  return Vote{sum+SUPPORT_EPS>=required,accepted,sum};}
 Vote no=endorse_rec(c,proposer,required,order,count,pos+1,accepted,u,eps);
 Vote yes=endorse_rec(c,proposer,required,order,count,pos+1,accepted|(1<<order[pos]),u,eps);
 double un=no.passed?u[order[pos]]:0,uy=yes.passed?u[order[pos]]:0;
 return uy>un+eps?yes:no;
}
inline Vote endorse(const State&s,int proposer,double required,int coalition,
 const double*u,int rotation,double eps) {
 int order[ACTORS],count=0;
 for(int z=0;z<s.n;++z){int i=(rotation+z)%s.n;
  if(i!=proposer&&(coalition&(1<<i)))order[count++]=i;}
 return endorse_rec(s.c,proposer,required,order,count,0,0,u,eps);
}
inline Vote best_coalition(const State&s,int proposer,double required,const double*u,
 int rotation,double eps,int&invited) {
 (void)rotation;invited=0;
 if(s.c[proposer]+SUPPORT_EPS>=required)return Vote{true,0,s.c[proposer]};
 int willing[ACTORS],count=0;
 for(int i=0;i<s.n;++i)if(i!=proposer&&u[i]>eps)willing[count++]=i;
 std::sort(willing,willing+count,[&](int a,int b){return s.c[a]>s.c[b];});
 double possible=s.c[proposer];int need=0;
 while(need<count&&possible+SUPPORT_EPS<required)possible+=s.c[willing[need++]];
 if(possible+SUPPORT_EPS<required)return Vote{};
 // Minimum cardinality is exact. Among feasible coalitions of that size,
 // select the smallest integer mask, matching legacy enumeration tie breaks.
 double fixed=s.c[proposer];int left=need;
 for(int bit=s.n-1;bit>=0;--bit){
  if(bit==proposer||u[bit]<=eps)continue;
  double lower[ACTORS];int available=0;
  for(int i=0;i<bit;++i)if(i!=proposer&&u[i]>eps)lower[available++]=s.c[i];
  std::sort(lower,lower+available,std::greater<double>());
  double attainable=fixed;
  for(int i=0;i<std::min(left,available);++i)attainable+=lower[i];
  if(available<left||attainable+SUPPORT_EPS<required){
   invited|=1<<bit;fixed+=s.c[bit];--left;
  }
 }
 // Every member is pivotal in a minimum-cardinality willing coalition;
 // backward induction therefore accepts all invitations, in any agenda order.
 return Vote{left==0&&fixed+SUPPORT_EPS>=required,invited,fixed};
}
inline double office_probability(const State&s,int actor,double exponent) {
 double other=0,weights[ACTORS]{},den=0;
 for(int i=0;i<s.n;++i)if(i!=s.leader){
  double power=s.c[i]*(1+s.k[i]);other+=power;weights[i]=std::pow(power,exponent);den+=weights[i];}
 double incumbent=contest(s.c[s.leader]*(1+s.k[s.leader]),other,exponent);
 return actor==s.leader?incumbent:(den>0?(1-incumbent)*weights[actor]/den:0);
}
inline void influence_value(const State&s,const Rule&r,int year,const double*p,
 double discount,double*out) {
 double ordinary[ACTORS]{},current[ACTORS]{};
 if(p[CONTROL_WEIGHT]<1)pivotal(s.c,s.n,s.leader,r.s,ordinary,s.spec->exact_limit,s.spec->samples);
 double total=annuity(discount,int(p[HORIZON])),emergency=0;
 if(s.active){if(p[CONTROL_WEIGHT]<1)pivotal(s.c,s.n,s.leader,r.se,current,s.spec->exact_limit,s.spec->samples);
  int duration=s.expiry<0?int(p[HORIZON]):std::max(0,std::min(int(p[HORIZON]),s.expiry-year));
  emergency=annuity(discount,duration);}
 for(int i=0;i<s.n;++i){
  double formal=ordinary[i]*total+(s.active?(current[i]-ordinary[i])*emergency:0);
  out[i]=p[CONTROL_WEIGHT]*s.c[i]*total+(1-p[CONTROL_WEIGHT])*formal;
 }
}
inline void political_delta(const State&from,const State&to,const Rule&r,int year,
 const double*p,double discount,double*out) {
 double oldv[ACTORS],newv[ACTORS];influence_value(from,r,year,p,discount,oldv);influence_value(to,r,year,p,discount,newv);
 for(int i=0;i<from.n;++i)out[i]=p[INFLUENCE]*(newv[i]-oldv[i])+
  p[OFFICE]*(office_probability(to,i,p[EXPONENT])-office_probability(from,i,p[EXPONENT]));
}
inline void restore(State&s) { s.active=false;s.captured=false;s.expiry=-1; }
inline void replace(State&s,int next,const double*p) {
 s.k[s.leader]=0;s.k[next]=0;s.leader=next;restore(s);
 s.proposal_oracle=s.leader_perfect||s.adopt[next];
 if(!p[EQUAL_INFO])s.fear*=.5;
}
inline void redistribute(State&s,int from,int to,double part) {
 double move=std::max(0.,std::min(s.c[from]-s.spec->floor,part*s.c[from]));
 s.c[from]-=move;s.c[to]+=move;s.k[from]=0;
}
inline double control_move(const State&s,const double*p) {
 if(!s.proposal_oracle)return 0;
 return std::max(0.,std::min((1-s.autonomy)*p[SHIFT]*std::min(p[SPEED],1-s.alignment),s.c[s.donor]-s.spec->floor));
}
inline State progressed(State s,const double*p) {
 double move=control_move(s,p);s.c[s.donor]-=move;s.c[s.recipient]+=move;
 if(s.proposal_oracle)s.alignment=std::min(1.,s.alignment+p[SPEED]);
 else s.private_alignment=std::min(1.,s.private_alignment+p[SPEED]);
 return s;
}
inline bool trigger(const State&s,const Rule&r,const World&w,int j,const Model&m,const double*p) {
 if(!r.se||s.active)return false;
 if(r.trigger==0)return s.c[s.donor]+SUPPORT_EPS>=*std::max_element(s.c,s.c+s.n);
 if(r.trigger==1)return near_threshold(w,j,m);
 double own=std::log1p(w.x[j][D]/m.c[RESEARCH_SCALE]);
 for(int k=0;k<m.n;++k)if(k!=j&&std::log1p(w.x[k][D]/m.c[RESEARCH_SCALE])>own+p[TIE])return true;
 return false;
}

// One country budget is partitioned into disjoint tranches. All tranches
// enter ONE fiscal ledger and ONE global physical chip market.
struct Detail {
 double share[3][ACTORS+1]{},J[3][ACTORS+1]{},O[3][ACTORS+1]{},T[3][ACTORS+1]{};
 double quality[3][ACTORS+1]{},oracle_actual[3]{},waste[3]{},slice_error[3]{};
 double external[3]{},external_service[3]{},domestic[3]{},domestic_service[3]{},ordinary[3]{},autonomous_J[3]{};
 double central_budget[3]{},autonomous_budget[3]{};
};
inline double effective_trust(const State&s,int i) {
 return s.leader_perfect&&i==s.leader?1.:s.trust[i];
}
inline void update_adoption(State&s,uint64_t seed,int path,int year,int country,bool reset) {
 const bool common=uniform(seed,path,year,country,1000)<s.spec->correlation;
 const double joint=uniform(seed,path,year,country,1001);
 for(int i=0;i<s.n;++i){
  bool retain=!reset&&uniform(seed,path,year,country,1100+i)<s.spec->persistence;
  if(!retain)s.natural_adopt[i]=(common?joint:uniform(seed,path,year,country,1200+i))<s.trust[i];
  s.adopt[i]=s.natural_adopt[i]||(s.leader_perfect&&i==s.leader);
 }
 s.proposal_oracle=s.adopt[s.leader];
}
inline int width_step(const World&w,int t,const int*modes,const bool*accepted_input,
 const bool*executed_input,const int*auto_executed,const double*fees,const double*pol,
 const Model&m,const double*p,const State*states,Step&r,Detail&d,State*next_states) {
 const int n=m.n;const double*c=m.c;r.next=w;d=Detail{};
 double pd[3],pe[3],sd[3],se[3],nd[3]{},ne[3]{},local_nd[3][ACTORS+1]{},local_ne[3][ACTORS+1]{};
 int mode[3];bool active[3][ACTORS+1]{},executed[3][ACTORS+1]{};
 double pool=0,external_total=0,ec[3];
 for(int j=0;j<n;++j){
  const State&s=states[j];next_states[j]=s;const double*v=m.country+j*FIELDS,*policy=pol+j*8;
  r.Y[j]=output(w,j,t,m);r.B0[j]=c[FUND]*r.Y[j];d.ordinary[j]=v[ORDINARY]*r.Y[j];
  r.near[j]=near_threshold(w,j,m);mode[j]=modes[j]==3?w.previous[j]:modes[j];
  pd[j]=c[AMORT]*w.x[j][LD];pe[j]=c[AMORT]*w.x[j][LE];
  sd[j]=pd[j]+c[RD]*w.x[j][LD];se[j]=pe[j]+c[RE]*w.x[j][LE];
  d.external_service[j]=se[j];
  double request=std::clamp(policy[4]+policy[5]*r.near[j],0.,2.)*r.B0[j];
  double room=std::max(c[DEBTCAP]*r.Y[j]-(w.x[j][LD]-pd[j]+w.x[j][LE]-pe[j]),0.);
  double share_sum=0;
  for(int z=0;z<=s.n;++z){
   double fraction=z==0?1-s.autonomy:s.autonomy*s.c[z-1];d.share[j][z]=fraction;share_sum+=fraction;
   active[j][z]=fraction>0&&(z==0?(accepted_input[j]&&modes[j]!=3):true);
   executed[j][z]=active[j][z]&&(z==0?executed_input[j]:bool(auto_executed[j]&(1<<(z-1))));
   double loan=fraction*std::min(request,room)*double(executed[j][z]);
   local_nd[j][z]=std::min(loan*(1-policy[6]),fraction*r.B0[j]);
   local_ne[j][z]=std::min(loan*policy[6],fraction*r.B0[j]*v[EXTACCESS]);
   nd[j]+=local_nd[j][z];ne[j]+=local_ne[j][z];
  }
  d.slice_error[j]=std::abs(share_sum-1.);pool+=r.B0[j];external_total+=ne[j];ec[j]=v[EC];
 }
 double external_ratio=std::min(1.,external_total>0?.5*pool/external_total:1.);
 double W[3],H0[3],E0[3],Ecap[3],a[3],cap[3];
 for(int j=0;j<n;++j){
  const State&s=states[j];const double*v=m.country+j*FIELDS;
  ne[j]*=external_ratio;d.external[j]=ne[j];
  d.domestic[j]=nd[j];d.domestic_service[j]=sd[j];
  r.B[j]=r.B0[j]+nd[j]+ne[j]-sd[j]-se[j];
  if(r.B[j]<-1e-8)return 201;
  double unborrowed=std::max(r.B0[j]-sd[j]-se[j],0.);
  double debt_gap=std::max(sd[j]+se[j]-r.B0[j],0.);
  double credit=nd[j]+ne[j],spendable_credit=std::max(credit-debt_gap,0.);
  r.fee[j]=std::min((1-s.autonomy)*unborrowed,fees[j]*r.B0[j]*(1-s.autonomy));
  r.O[j]=r.T[j]=r.J[j]=0;double allocated=0;
  for(int z=0;z<=s.n;++z){
   double local_credit=local_nd[j][z]+external_ratio*local_ne[j][z];
   double budget=d.share[j][z]*unborrowed+(credit>0?spendable_credit*local_credit/credit:0.);
   allocated+=budget;
   if(z==0)d.central_budget[j]=budget;else d.autonomous_budget[j]+=budget;
   int local_mode=z==0?mode[j]:0;
   bool paused=z==0?modes[j]==3:false;
   double overhead=paused?0.:(c[OVER0+local_mode]+(z==0?c[SWITCH]*(local_mode!=w.previous[j]):0.))*d.share[j][z]*r.B0[j];
   d.O[j][z]=std::min(budget,overhead+(z==0?r.fee[j]:0.));
   d.T[j][z]=active[j][z]&&local_mode==1?std::min(c[COMP]*budget,std::max(budget-d.O[j][z],0.)):0.;
   d.J[j][z]=executed[j][z]?std::max(budget-d.O[j][z]-d.T[j][z],0.):0.;
   r.O[j]+=d.O[j][z];r.T[j]+=d.T[j][z];r.J[j]+=d.J[j][z];
   if(z)d.autonomous_J[j]+=d.J[j][z];
  }
  d.slice_error[j]=std::max(d.slice_error[j],std::abs(allocated-r.B[j])/std::max(1.,r.B0[j]));
  double refund=r.B[j]-r.O[j]-r.T[j]-r.J[j];
  r.C[j]=r.Y[j]-d.ordinary[j]-r.B0[j]-nd[j]+sd[j]+r.T[j]+refund;
  r.next.x[j][LD]+=nd[j]-pd[j];r.next.x[j][LE]+=ne[j]-pe[j];
  if(r.C[j]<-1e-8||(r.next.x[j][LD]+r.next.x[j][LE])/r.Y[j]>c[DEBTCAP]+1e-8||
   !std::isfinite(r.C[j])||std::abs(r.Y[j]+ne[j]-se[j]-r.C[j]-d.ordinary[j]-r.O[j]-r.J[j])>1e-7*std::max(1.,r.Y[j]))return 202;
  W[j]=.40*r.J[j];H0[j]=.88*w.x[j][H];E0[j]=.95*w.x[j][E];
  Ecap[j]=std::max(E0[j],m.gridcap[(size_t)t*n+j]);
  a[j]=std::max(W[j]+ec[j]*(E0[j]-H0[j]),0.);
  cap[j]=std::min(v[ACCESS]*m.supply[t],std::max(Ecap[j]-H0[j],0.));
 }
 const double price=market(n,W,a,cap,ec,m.supply[t],c[::FLOOR],m.analytic);double qsum=0;
 for(int j=0;j<n;++j){
  const State&s=states[j];State&ns=next_states[j];const double*v=m.country+j*FIELDS;
  double Q=std::min(cap[j],std::min(W[j]/price,a[j]/(price+ec[j])));qsum+=Q;
  double chip=Q*price,energy=std::min(std::max(W[j]-chip,0.),std::max(Ecap[j]-E0[j],0.)*ec[j]);
  double work=std::min(.15*r.J[j]*v[PPP]/c[RESEARCH_COST],std::min(w.x[j][H],w.x[j][E])*c[RESEARCH_FRAC]);
  double research=work*c[RESEARCH_COST]/v[PPP],I=std::log1p(w.x[j][D]/c[RESEARCH_SCALE]),frontier=1+.1*I;
  for(int k=0;k<3;++k)frontier+=c[JUMP0+k]*(I>=k+1.);
  double adopt=frontier>w.x[j][F]+1e-12?.15*r.J[j]:0.;
  double extra=r.J[j]-chip-energy-research-adopt;
  if(extra<-1e-7)return 203;
  bool productive=r.J[j]>0&&(extra>0||work>0||Q>0||energy>0);
  // Progress belongs to the tranche that actually invested, not to the full
  // country merely because one small autonomous experiment succeeded.
  if(productive&&d.J[j][0]>0)ns=progressed(ns,p);
  double quality_sum=0;
  for(int z=0;z<=s.n;++z){
   bool oracle=z==0?s.proposal_oracle:s.adopt[z-1];double alignment;
   if(z==0)alignment=oracle?ns.alignment:ns.private_alignment;
   else {
    double&al=oracle?ns.actor_alignment[z-1]:ns.actor_private_alignment[z-1];
    if(productive&&d.J[j][z]>0)al=std::min(1.,al+p[SPEED]);
    alignment=al;
   }
   double quality=std::clamp(alignment,0.,1.)*(oracle?1.:s.spec->quality);
   d.quality[j][z]=quality;quality_sum+=quality*d.J[j][z];
   if(oracle)d.oracle_actual[j]+=alignment*d.J[j][z];
  }
  double efficiency=r.J[j]>0?quality_sum/r.J[j]:0.;d.waste[j]=(1-efficiency)*r.J[j];
  r.next.x[j][K]=.96*w.x[j][K]+(d.ordinary[j]+efficiency*extra)*v[PPP];
  r.next.x[j][H]=H0[j]+efficiency*Q;r.next.x[j][E]=E0[j]+efficiency*energy/ec[j];
  r.next.x[j][D]=w.x[j][D]+efficiency*s.skill*work;
  r.next.x[j][F]=w.x[j][F]+efficiency*s.skill*(frontier-w.x[j][F])*(-std::expm1(-20*adopt/r.Y[j]));
  r.next.previous[j]=mode[j];r.productive[j]=productive;
 }
 return qsum-m.supply[t]>1e-7?204:0;
}

// Conditional technical forecasts freeze the currently observed plan types.
// They do not sample future trust, shocks, turns, elections, or imitation.
inline int technical_continuation(World world,int year,int steps,const State*states,
 const double*pol,const Model&m,const double*p,const double*alignment0,const double*skill0,double*pv) {
 State forecast[3];std::copy(states,states+m.n,forecast);bool yes[3]={true,true,true};
 int modes[3],auto_ex[3];double fees[3]{};double discount=1;
 for(int j=0;j<m.n;++j){pv[j]=0;forecast[j].alignment=alignment0[j];forecast[j].skill=skill0[j];
  modes[j]=states[j].compensation?1:0;auto_ex[j]=(1<<states[j].n)-1;}
 for(int k=0;k<steps;++k){
  Step step;Detail detail;State next[3];
  if(width_step(world,year+k,modes,yes,yes,auto_ex,fees,pol,m,p,forecast,step,detail,next))return 1;
  for(int j=0;j<m.n;++j){pv[j]+=discount*step.C[j];next[j].skill+=(1-next[j].skill)*p[RECOVERY];}
  std::copy(next,next+m.n,forecast);world=step.next;discount*=m.discount;
 }
 return 0;
}
inline int project_values(const World&w,int year,int focal,const State*states,bool grant,
 const double*pol,const Model&m,const double*p,Valuation&v) {
 int modes[3],auto_ex[3];bool yes[3]={true,true,true},ex[3]={true,true,true};double fees[3]{};
 for(int j=0;j<m.n;++j){modes[j]=states[j].compensation?1:0;auto_ex[j]=(1<<states[j].n)-1;}
 modes[focal]=3;yes[focal]=ex[focal]=false;
 Step pause;Detail detail;State next[3];double pv[3],align[3],skill[3];
 if(width_step(w,year,modes,yes,ex,auto_ex,fees,pol,m,p,states,pause,detail,next))return 1;
 for(int j=0;j<m.n;++j){align[j]=next[j].alignment;skill[j]=next[j].skill;}
 if(technical_continuation(pause.next,year+1,m.horizon-1,next,pol,m,p,align,skill,pv))return 1;
 v.baseline=pause.C[focal]+m.discount*pv[focal];v.pause_cash=0;
 fees[focal]=grant?p[GRANT_COST]:0;
 for(int mode=0;mode<3;++mode){modes[focal]=mode;yes[focal]=true;
  for(int branch=1;branch<=2;++branch){ex[focal]=branch==2;Step step;Detail d;State after[3];
   if(width_step(w,year,modes,yes,ex,auto_ex,fees,pol,m,p,states,step,d,after))return 1;
   for(int j=0;j<m.n;++j){align[j]=after[j].alignment;skill[j]=after[j].skill;}
   if(technical_continuation(step.next,year+1,m.horizon-1,after,pol,m,p,align,skill,pv))return 1;
   v.branch_pv[mode][branch]=step.C[focal]+m.discount*pv[focal]-v.baseline;
   v.branch_t[mode][branch]=d.T[focal][0];
   v.branch_productive[mode][branch]=step.productive[focal]&&d.J[focal][0]>0;
  }
 }
 return 0;
}
inline bool donor_compensated(const State&s,const Valuation&v,int mode,int target,
 double fund,const double*p,double discount) {
 double move=control_move(s,p);if(move<=SUPPORT_EPS)return false;
 if(mode!=1||target!=s.donor||v.branch_t[mode][2]<=0)return false;
 double required=(1+s.k[s.donor])*p[INFLUENCE]*p[CONTROL_WEIGHT]*move*annuity(discount,int(p[HORIZON]));
 return v.branch_t[mode][2]/fund+SUPPORT_EPS>=required;
}
inline double execution_probability(const State&s,int mode,bool compensated,int climate,
 const Model&m,const double*p) {
 bool loses=control_move(s,p)>SUPPORT_EPS;
 double resistance=loses&&!compensated?s.c[s.donor]*(1+s.k[s.donor]):0;
 return m.c[EXEC0+climate*3+mode]*std::exp(-p[BETA]*resistance);
}
struct UtilityTerms {
 double a[ACTORS]{},b[ACTORS]{},z[ACTORS]{},failed_office[ACTORS]{},next_office[ACTORS]{},old_office[ACTORS]{};
};
inline UtilityTerms utility_terms(const State&s,const Rule&r,bool grant,int year,
 const double*p,double discount) {
 UtilityTerms terms;
 State failed=s,next=progressed(s,p);
 if(grant){failed.active=next.active=true;failed.expiry=next.expiry=r.tau?year+r.tau:-1;}
 influence_value(s,r,year,p,discount,terms.z);influence_value(failed,r,year,p,discount,terms.a);influence_value(next,r,year,p,discount,terms.b);
 for(int i=0;i<s.n;++i){terms.failed_office[i]=office_probability(failed,i,p[EXPONENT]);
  terms.next_office[i]=office_probability(next,i,p[EXPONENT]);terms.old_office[i]=office_probability(s,i,p[EXPONENT]);}
 return terms;
}
inline void utilities(const State&s,const Valuation&v,int mode,int target,
 double execution,double fund,const double*p,const double*noise,const UtilityTerms&terms,double*out) {
 double success=execution*double(v.branch_productive[mode][2]);
 double cash=p[VALUE_SCALE]*((1-execution)*v.branch_pv[mode][1]+execution*v.branch_pv[mode][2])/fund;
 double transfer=((1-execution)*v.branch_t[mode][1]+execution*v.branch_t[mode][2])/fund;
 for(int i=0;i<s.n;++i){
  double power=(1-success)*terms.a[i]+success*terms.b[i]-terms.z[i];
  double career=(1-success)*terms.failed_office[i]+success*terms.next_office[i]-terms.old_office[i];
  if(i==s.donor&&control_move(s,p)>SUPPORT_EPS){if(power<0)power*=1+s.k[i];if(career<0)career*=1+s.k[i];}
  double sig=p[SIGMA]+(p[EQUAL_INFO]?0:s.fear);
  out[i]=s.c[i]*(cash+sig*noise[i])+(double(i==target)-s.c[i])*transfer+p[INFLUENCE]*power+p[OFFICE]*career;
 }
}
inline Choice choose(const State&s,const Rule&r,const Valuation*values,bool can_grant,
 int year,double fund,int climate,const Model&m,const double*p,const double*noise,int rotation) {
 Choice best;
 UtilityTerms terms[2];
 for(int grant=0;grant<=int(can_grant);++grant)terms[grant]=utility_terms(s,r,grant,year,p,m.discount);
 for(int grant=0;grant<=int(can_grant);++grant)for(int mode=0;mode<3;++mode){
  if(mode==1&&!s.compensation)continue;
  int last=mode==1?s.n:1;
  for(int q=0;q<last;++q){int target=mode==1?q:-1;
   bool compensated=donor_compensated(s,values[grant],mode,target,fund,p,m.discount);
   double execution=execution_probability(s,mode,compensated,climate,m,p),u[ACTORS];
   utilities(s,values[grant],mode,target,execution,fund,p,noise,terms[grant],u);
   if(u[s.leader]<=best.u[s.leader]+p[TIE])continue;
   int coalition=0;Vote vote=best_coalition(s,s.leader,threshold(s,r),u,rotation,p[TIE],coalition);
   if(!vote.passed)continue;
   best.mode=mode;best.target=target;best.grant=grant;best.compensated=compensated;
   best.execution=execution;best.coalition=coalition;best.accepted=vote.accepted;best.support=vote.support;
   std::copy(u,u+s.n,best.u);
  }
 }
 return best;
}

inline void purge_branch(State&s,int target,bool success,const double*p) {
 int old=s.leader;
 if(success){redistribute(s,target,old,p[PURGE_SHARE]);s.skill*=1-p[XI];s.fear+=p[FEAR_INC];}
 else {redistribute(s,old,target,p[PURGE_SHARE]);replace(s,target,p);}
}
inline int future_cash(const World&w,int year,int focal,const State*states,const State&own,
 const double*pol,const Model&m,const double*p,double&value) {
 State forecast[3];std::copy(states,states+m.n,forecast);forecast[focal]=own;
 double align[3],skill[3],pv[3];for(int j=0;j<m.n;++j){
  align[j]=j==focal?own.alignment:states[j].alignment;skill[j]=j==focal?own.skill:states[j].skill;}
 if(technical_continuation(w,year+1,std::max(0,m.horizon-1),forecast,pol,m,p,align,skill,pv))return 1;
 value=m.discount*pv[focal];return 0;
}
inline int choose_purge(const State&s,const Rule&r,int year,int focal,const State*states,
 const World&next,const Step&current,const double*pol,const Model&m,const double*p) {
 if(!r.purge||!p[PURGES]||p[CHI]*current.Y[focal]>current.C[focal]+SUPPORT_EPS)return -1;
 double base;if(future_cash(next,year,focal,states,s,pol,m,p,base))return -2;
 double fund=current.Y[focal]*m.c[FUND],best=p[TIE];int chosen=-1;
 for(int target=0;target<s.n;++target)if(target!=s.leader){
  State yes=s,no=s;purge_branch(yes,target,true,p);purge_branch(no,target,false,p);
  double cy,cn;if(future_cash(next,year,focal,states,yes,pol,m,p,cy)||future_cash(next,year,focal,states,no,pol,m,p,cn))return -2;
  double uy[ACTORS],un[ACTORS];political_delta(s,yes,r,year,p,m.discount,uy);political_delta(s,no,r,year,p,m.discount,un);
  double probability=contest(s.c[s.leader],s.c[target]*(1+s.k[target]),p[EXPONENT]);
  int leader=s.leader;
  double expected=probability*(uy[leader]+s.c[leader]*p[VALUE_SCALE]*(cy-base)/fund)+
      (1-probability)*(un[leader]+s.c[leader]*p[VALUE_SCALE]*(cn-base)/fund)-s.c[leader]*p[CHI]/m.c[FUND];
  if(expected>best){best=expected;chosen=target;}
 }
 return chosen;
}
inline int strongest_other(const State&s,int rotation) {
 int winner=-1;double best=-1;
 for(int z=0;z<s.n;++z){int i=(rotation+z)%s.n;if(i==s.leader)continue;
  double power=s.c[i]*(1+s.k[i]);if(power>best+SUPPORT_EPS){best=power;winner=i;}}
 return winner;
}
inline void expire(State&s,const Rule&r,int year,const double*p,const Model&m,double draw,
 double available,PowerLog&log,double*metrics,int rotation) {
 if(!s.active||s.captured||s.expiry<0||year+1<s.expiry)return;
 State ordinary=s;restore(ordinary);
 if(p[AUTO_RETURN]){s=ordinary;return;}
 State yes=s,no=ordinary;yes.captured=true;yes.capture_ever=true;yes.expiry=-1;
 int challenger=strongest_other(s,rotation),old=s.leader;
 redistribute(no,old,challenger,p[PURGE_SHARE]);replace(no,challenger,p);
 double uy[ACTORS],un[ACTORS];political_delta(ordinary,yes,r,year+1,p,m.discount,uy);political_delta(ordinary,no,r,year+1,p,m.discount,un);
 double opposition=0;for(int i=0;i<s.n;++i)if(i!=old)opposition+=s.c[i]*(1+s.k[i]);
 double probability=contest(s.c[old]*(1+s.k[old]),opposition,p[EXPONENT]);
 double gain=probability*uy[old]+(1-probability)*un[old]-s.c[old]*p[RESIST_COST]/m.c[FUND];
 if(gain<=p[TIE]||p[RESIST_COST]>available+SUPPORT_EPS){s=ordinary;return;}
 log.cost+=p[RESIST_COST];metrics[RESISTS]+=1;
 s=draw<probability?yes:no;
}
inline bool legal_challenge(State&s,const Rule&r,int year,const double*p,const Model&m,
 bool election,PowerLog&log,int rotation) {
 double required=election?.51:r.r;if(!required)return false;
 // Public rotating agenda, first feasible profitable replacement. Refusing
 // an election proposal means the incumbent is re-elected, not forced out.
 for(int z=0;z<s.n;++z){int candidate=(rotation+z)%s.n;if(candidate==s.leader)continue;
  State next=s;replace(next,candidate,p);double u[ACTORS];political_delta(s,next,r,year+1,p,m.discount,u);
  if(u[candidate]<=p[TIE])continue;
  int coalition=0;Vote vote=best_coalition(s,candidate,required,u,rotation,p[TIE],coalition);
  // The incumbent is never a participant in an absolute opposition recall.
  if(coalition&(1<<s.leader)){
   double without[ACTORS];std::copy(u,u+s.n,without);without[s.leader]=-1e100;
   vote=best_coalition(s,candidate,required,without,rotation,p[TIE],coalition);}
  if(vote.passed){log.vote=true;log.vote_support=vote.support;s=next;return true;}
 }
 return false;
}
inline bool coup_challenge(State&s,const Rule&r,int year,const double*p,const Model&m,
 double draw,double available,PowerLog&log,int rotation) {
 if(p[RESIST_COST]>available+SUPPORT_EPS)return false;
 for(int z=0;z<s.n;++z){int candidate=(rotation+z)%s.n;if(candidate==s.leader)continue;
  int chosen=0;double best=p[TIE],chosen_probability=0;int old=s.leader;
  State yes=s,no=s;redistribute(yes,old,candidate,p[PURGE_SHARE]);replace(yes,candidate,p);
  redistribute(no,candidate,old,p[PURGE_SHARE]);
  double uy[ACTORS],un[ACTORS];political_delta(s,yes,r,year+1,p,m.discount,uy);political_delta(s,no,r,year+1,p,m.discount,un);
  auto inspect=[&](int mask,bool prune){
   if(!(mask&(1<<candidate))||(mask&(1<<old)))return;
   for(int iteration=0;iteration<=s.n;++iteration){
    double support=0;for(int i=0;i<s.n;++i)if(mask&(1<<i))support+=s.c[i]*(1+s.k[i]);
    double probability=contest(support,s.c[old]*(1+s.k[old]),p[EXPONENT]);
    int unwilling=0;double gain[ACTORS];
    for(int i=0;i<s.n;++i){gain[i]=probability*uy[i]+(1-probability)*un[i]-s.c[i]*p[RESIST_COST]/m.c[FUND];
     if((mask&(1<<i))&&gain[i]<=p[TIE])unwilling|=1<<i;}
    if(!unwilling){if(gain[candidate]>best){best=gain[candidate];chosen=mask;chosen_probability=probability;}return;}
    if(!prune||(unwilling&(1<<candidate)))return;
    mask&=~unwilling;
   }
  };
  if(s.n<=s.spec->exact_limit){
   for(int mask=0;mask<(1<<s.n);++mask)inspect(mask,false);
  }else{
   // Deterministic bounded search on the SAME node: no groups, leaders,
   // vetoes, or resources are created by the numerical approximation.
   int order[ACTORS],count=0;
   for(int i=0;i<s.n;++i)if(i!=candidate&&i!=old)order[count++]=i;
   std::sort(order,order+count,[&](int a,int b){
    double pa=s.c[a]*(1+s.k[a]),pb=s.c[b]*(1+s.k[b]);
    return pa==pb?a<b:pa>pb;});
   int mask=1<<candidate;inspect(mask,true);
   for(int i=0;i<count;++i){mask|=1<<order[i];inspect(mask,true);}
   // Reverse prefixes broaden the search without any hidden political layer.
   mask=1<<candidate;
   for(int i=count-1;i>=0;--i){mask|=1<<order[i];inspect(mask,true);}
   for(int ordering=2;ordering<s.spec->coup_orderings;++ordering){
    std::sort(order,order+count,[&](int a,int b){
     uint64_t ka=mix(0xc0a1f03ULL^mix(uint64_t(ordering))^mix(uint64_t(a)+0x31000001ULL));
     uint64_t kb=mix(0xc0a1f03ULL^mix(uint64_t(ordering))^mix(uint64_t(b)+0x31000001ULL));
     return ka==kb?a<b:ka<kb;});
    mask=1<<candidate;
    for(int i=0;i<count;++i){mask|=1<<order[i];inspect(mask,true);}
   }
  }
  if(chosen){log.coup=true;log.cost+=p[RESIST_COST];
   if(draw<chosen_probability){redistribute(s,old,candidate,p[PURGE_SHARE]);replace(s,candidate,p);return true;}
   redistribute(s,candidate,old,p[PURGE_SHARE]);return false;}
 }
 return false;
}

// Observable one-step productive gain is attributed to the tranches that
// delivered it. Transaction costs are deducted; investment itself remains an
// asset, not a second destruction of wealth. This only reallocates CONTROL:
// no additional money, physical capital, or GDP is injected into the ledger.
inline int learn_and_reallocate(State&s,const State&before,const World&w,
 const Step&step,const Detail&d,int j,int year,const Model&m,const double*p) {
 World ordinary_only=w;const double*v=m.country+j*FIELDS;
 ordinary_only.x[j][K]=.96*w.x[j][K]+d.ordinary[j]*v[PPP];
 double incremental=std::max(0.,output(step.next,j,year+1,m)-output(ordinary_only,j,year+1,m));
 double productive=0;for(int z=0;z<=s.n;++z)productive+=d.quality[j][z]*d.J[j][z];
 double central=productive>0?incremental*d.quality[j][0]*d.J[j][0]/productive:0.;
 for(int i=0;i<s.n;++i){
  double local=productive>0?incremental*d.quality[j][i+1]*d.J[j][i+1]/productive:0.;
  double cost=before.c[i]*d.O[j][0]+d.O[j][i+1];
  double allocation=step.B0[j]*before.c[i];
  s.returns[i]=allocation>0?(before.c[i]*central+local-cost)/allocation:0.;
 }
 // Resource selection acts on observed autonomous return differences. With
 // zero autonomy every owner receives the same central per-resource return.
 if(s.autonomy>0&&s.spec->selection_rate>0){
  double free=1-s.n*s.spec->floor,adjusted[ACTORS],sum=0;
  for(int i=0;i<s.n;++i){adjusted[i]=std::max(0.,s.c[i]-s.spec->floor)*
    std::exp(std::clamp(s.spec->selection_rate*s.returns[i],-20.,20.));sum+=adjusted[i];}
  if(sum>0)for(int i=0;i<s.n;++i)s.c[i]=s.spec->floor+free*adjusted[i]/sum;
 }
 int teacher=-1;double best=0;
 for(int i=0;i<s.n;++i){
  bool observed=before.c[i]>0&&(d.J[j][i+1]>0||(i==before.leader&&d.J[j][0]>0));
  if(observed&&s.returns[i]>best+SUPPORT_EPS){best=s.returns[i];teacher=i;}
 }
 int changed=0;
 if(teacher>=0&&s.spec->eta>0){
  for(int i=0;i<s.n;++i){
   double advantage=std::max(0.,best-s.returns[i]);
   double fraction=s.spec->eta*advantage/(1+std::abs(best)+std::abs(s.returns[i]));
   double next=s.trust[i]+fraction*(double(before.adopt[teacher])-s.trust[i]);
   changed+=std::abs(next-s.trust[i])>SUPPORT_EPS;s.trust[i]=std::clamp(next,0.,1.);
  }
 }
 return changed;
}

inline int run(const double*profile,int n,int years,int path,uint64_t seed,const Model&m,
 const double*p,const WidthConfig&spec,int actors,const double*weights,const double*trusts,
 const double*autonomy,double*out,double*trace) {
 World world{};State states[3];Rule rules[3];int climate[3],oss_streak[3]{};
 double metrics[3][NM]{},plan_sum[3]{},actual_sum[3]{},peak[3]{},pol[24]{};
 for(int j=0;j<n;++j){
  pol[j*8+4]=1;const double*v=m.country+j*FIELDS;
  world.x[j][K]=v[K0];world.x[j][H]=v[HINIT];world.x[j][E]=v[EINIT];world.x[j][F]=1;
  initialize(states[j],actors,weights+j*actors,trusts+((size_t)path*n+j)*actors,spec,autonomy[j],j);
  rules[j]=rule_from(profile+j*8);
  states[j].compensation=rules[j].compensation?rules[j].compensation>0:bool(p[COMP_ENABLED]);
  climate[j]=uniform(seed,path,0,j,11)<.5;metrics[j][HIT]=years+1;metrics[j][OSS_YEAR]=years+1;peak[j]=v[GDP];
  metrics[j][APPROX_USED]=actors>spec.exact_limit;
  State&s=states[j];int pair=int(uniform(seed,path,0,j,12)*s.n*(s.n-1));
  s.donor=pair/(s.n-1);s.recipient=(s.donor+1+pair%(s.n-1))%s.n;
 }
 for(int t=0;t<years;++t){
  int modes[3]={3,3,3},auto_ex[3]{};bool accepted[3]{},executed[3]{},changed[3]{};
  double fees[3]{},vote_threshold[3]{};Choice choices[3];PowerLog power[3];
  for(int j=0;j<n;++j){State&s=states[j];bool turn=false;
   if(t>0){if(p[FORCED_TURNS]>=0){int k=int(p[FORCED_TURNS]);
     for(int z=1;z<=k;++z)if(t==z*years/(k+1))turn=true;}
    else turn=uniform(seed,path,t,j,0)<-std::expm1(-p[LAMBDA]);}
   if(turn){
    if(!s.lag_done&&s.turns>0)metrics[j][LAG_CENSOR]+=1;
    if(s.age>=int(p[DURATION])){metrics[j][DUR_N]+=1;metrics[j][DUR_OK]+=s.duration_ok;}
    s.donor=s.recipient;s.recipient=(s.donor+1+int(uniform(seed,path,t,j,1)*(s.n-1)))%s.n;
    s.alignment=s.private_alignment=0;
    std::fill(s.actor_alignment,s.actor_alignment+ACTORS,0.);
    std::fill(s.actor_private_alignment,s.actor_private_alignment+ACTORS,0.);
    s.age=0;s.lag_done=false;s.duration_ok=true;s.turns++;changed[j]=true;
   }
   update_adoption(s,seed,path,t,j,t==0||turn);
   for(int i=0;i<s.n;++i)if(s.c[i]>0&&uniform(seed,path,t,j,1300+i)<m.c[EXEC0+climate[j]*3])auto_ex[j]|=1<<i;
  }
  State observed[3];std::copy(states,states+n,observed);
  for(int j=0;j<n;++j){State&s=states[j];const Rule&r=rules[j];Valuation vals[2];
   bool can_grant=trigger(s,r,world,j,m,p);
   if(project_values(world,t,j,observed,false,pol,m,p,vals[0]))return 301;
   if(can_grant&&project_values(world,t,j,observed,true,pol,m,p,vals[1]))return 302;
   double noise[ACTORS];for(int i=0;i<s.n;++i)noise[i]=normal(seed,path,t,j,20+i);
   vote_threshold[j]=threshold(s,r);
   choices[j]=choose(s,r,vals,can_grant,t,output(world,j,t,m)*m.c[FUND],climate[j],m,p,noise,t%s.n);
   const Choice&choice=choices[j];modes[j]=choice.mode;accepted[j]=choice.mode!=3;
   if(choice.grant){s.active=true;s.expiry=r.tau?t+r.tau:-1;fees[j]=p[GRANT_COST];metrics[j][GRANTS]+=1;}
   executed[j]=accepted[j]&&uniform(seed,path,t,j,3)<choice.execution;
  }
  State funded[3];Step step;Detail detail;
  int status=width_step(world,t,modes,accepted,executed,auto_ex,fees,pol,m,p,states,step,detail,funded);
  if(status)return status;
  std::copy(funded,funded+n,states);
  int ideal_modes[3]={1,1,1};bool yes[3]={true,true,true};double nofees[3]{};Step ideal;
  if(advance(world,t,ideal_modes,yes,yes,nofees,pol,m,ideal))return 304;
  int imitation[3]{};double resource_share[3]{},any_oracle[3]{};
  for(int j=0;j<n;++j){
   imitation[j]=learn_and_reallocate(states[j],observed[j],world,step,detail,j,t,m,p);
   const State&before=observed[j];
   resource_share[j]=(1-before.autonomy)*double(before.proposal_oracle);
   bool any=(1-before.autonomy)>0&&before.proposal_oracle;
   for(int i=0;i<before.n;++i){resource_share[j]+=before.autonomy*before.c[i]*double(before.adopt[i]);
    any=any||(before.autonomy>0&&before.c[i]>0&&before.adopt[i]);}
   any_oracle[j]=any;
  }
  State power_observed[3];std::copy(states,states+n,power_observed);
  for(int j=0;j<n;++j){State&s=states[j];const Rule&r=rules[j];int old=s.leader;
   double gross_output=step.Y[j];
   int target=choose_purge(s,r,t,j,power_observed,step.next,step,pol,m,p);
   if(target==-2)return 306;
   if(target>=0){double probability=contest(s.c[s.leader],s.c[target]*(1+s.k[target]),p[EXPONENT]);
    int channel=s.n<=6?30+target:2000+target;
    bool won=uniform(seed,path,t,j,channel)<probability;
    purge_branch(s,target,won,p);power[j].purge_target=target;power[j].purge_success=won;
    power[j].cost+=p[CHI];metrics[j][PURGE_N]+=1;metrics[j][PURGE_OK]+=won;
   }
   if(s.leader==old)expire(s,r,t,p,m,uniform(seed,path,t,j,8),
     step.C[j]/step.Y[j]-power[j].cost,power[j],metrics[j],t%s.n);
   if(s.leader==old){bool election=p[ELECTIONS]&&r.te&&(t+1)%r.te==0;
    bool removed=legal_challenge(s,r,t,p,m,election,power[j],t%s.n);
    if(!removed)coup_challenge(s,r,t,p,m,uniform(seed,path,t,j,s.n<=6?40:2100),
       step.C[j]/step.Y[j]-power[j].cost,power[j],t%s.n);
   }
   if(s.leader!=old)metrics[j][ELECTION_N]+=1;
   double destruction=step.Y[j]*power[j].cost;
   metrics[j][POWER_LOSS]+=destruction;
   if(power[j].purge_target>=0)metrics[j][PURGE_LOSS]+=step.Y[j]*p[CHI];
   step.Y[j]-=destruction;step.C[j]-=destruction;
   metrics[j][GDP_END]=step.Y[j];metrics[j][GDP_CUMULATIVE]+=step.Y[j];
   s.age++;
   double oracle_alignment=(1-s.autonomy)*s.alignment;
   for(int i=0;i<s.n;++i)oracle_alignment+=s.autonomy*observed[j].c[i]*s.actor_alignment[i];
   if(!s.lag_done&&oracle_alignment>=.8-p[TIE]){s.lag_done=true;if(s.turns>0)metrics[j][LAG_OK]+=1;}
   double scheduled=std::min(1.,s.age*p[SPEED]),plan=ideal.J[j]*scheduled,actual=detail.oracle_actual[j];
   plan_sum[j]+=plan;actual_sum[j]+=std::min(actual,plan);
   double wannual=plan>0?std::min(actual,plan)/plan:0;
   if(s.age<=int(p[DURATION])&&actual<=SUPPORT_EPS)s.duration_ok=false;
   double R=entrenched(s);metrics[j][R_AVG]+=R;
   double maximum_R=std::pow(1-(s.n-1)*spec.floor,2)+(s.n-1)*spec.floor*spec.floor;
   oss_streak[j]=R/maximum_R>=p[OSS_THRESHOLD]?oss_streak[j]+1:0;
   if(oss_streak[j]>=int(p[OSS_DURATION])&&metrics[j][OSS_YEAR]>years)
    metrics[j][OSS_YEAR]=t+2-int(p[OSS_DURATION]);
   peak[j]=std::max(peak[j],step.Y[j]);if(step.Y[j]<(1-p[CATASTROPHE])*peak[j])metrics[j][CATA]=1;
   metrics[j][WASTE]+=detail.waste[j];
   double residual=step.Y[j]+detail.external[j]-detail.external_service[j]-step.C[j]-detail.ordinary[j]-step.O[j]-step.J[j];
   metrics[j][FISCAL_ERROR]=std::max(metrics[j][FISCAL_ERROR],std::abs(residual)/std::max(1.,gross_output));
   double intelligence=std::log1p(step.next.x[j][D]/m.c[RESEARCH_SCALE]);
   if(intelligence>=p[AI_TARGET]&&metrics[j][HIT]>years)metrics[j][HIT]=t+1;
   double total=0,trust_average=0;for(int i=0;i<s.n;++i){total+=s.c[i];trust_average+=effective_trust(s,i)/s.n;
    if(s.c[i]<spec.floor-1e-10||s.k[i]<0||s.k[i]>1||s.trust[i]<0||s.trust[i]>1||step.C[j]<-1e-8)return 307;}
   double control_error=std::abs(total-1.);if(control_error>1e-10)return 308;
   metrics[j][TRUST_MEAN]+=trust_average;metrics[j][ORACLE_SHARE]+=resource_share[j];
   metrics[j][AUTONOMY_SHARE]+=s.autonomy;metrics[j][IMITATION_STEPS]+=imitation[j];
   metrics[j][CONTROL_ERROR]=std::max(metrics[j][CONTROL_ERROR],control_error);
   metrics[j][SLICE_ERROR]=std::max(metrics[j][SLICE_ERROR],detail.slice_error[j]);
   metrics[j][ORACLE_ANY]+=any_oracle[j];
   if(trace){double*tr=trace+((size_t)t*n+j)*NT;
    tr[0]=step.Y[j];tr[1]=wannual;tr[2]=R;tr[3]=oracle_alignment;tr[4]=s.captured;tr[5]=s.leader;
    tr[6]=s.active&&!s.captured;tr[7]=power[j].purge_target>=0;tr[8]=changed[j];
    for(int i=0;i<3;++i){tr[9+i]=s.c[i];tr[12+i]=s.k[i];}
    tr[15]=s.skill;tr[16]=p[SIGMA]+(p[EQUAL_INFO]?0:s.fear);tr[17]=modes[j];tr[18]=s.age;
    tr[19]=actual;tr[20]=plan;tr[21]=metrics[j][HIT];tr[22]=s.duration_ok;
    for(int i=3;i<6;++i){tr[23+i-3]=s.c[i];tr[26+i-3]=s.k[i];}
    tr[29]=vote_threshold[j];tr[30]=choices[j].coalition;tr[31]=choices[j].accepted;
    tr[32]=choices[j].target;tr[33]=choices[j].compensated;tr[34]=choices[j].execution;
    tr[35]=accepted[j];tr[36]=executed[j];tr[37]=power[j].purge_target;tr[38]=power[j].purge_success;
    tr[39]=power[j].cost;tr[40]=old;tr[41]=s.capture_ever;tr[42]=s.expiry;tr[43]=step.C[j];
    tr[44]=power[j].coup;tr[45]=power[j].vote;tr[46]=power[j].vote_support;tr[47]=choices[j].grant;
    tr[48]=choices[j].support;tr[49]=observed[j].leader;
    for(int i=0;i<6;++i)tr[50+i]=observed[j].c[i];
    for(int i=0;i<ACTORS;++i){tr[56+i]=s.c[i];tr[76+i]=s.k[i];
     tr[96+i]=i<s.n?effective_trust(s,i):0.;tr[116+i]=observed[j].adopt[i];tr[136+i]=s.returns[i];}
    tr[156]=trust_average;tr[157]=resource_share[j];tr[158]=s.autonomy;tr[159]=imitation[j];
    tr[160]=metrics[j][APPROX_USED];tr[161]=control_error;tr[162]=detail.slice_error[j];tr[163]=any_oracle[j];
    tr[164]=world.x[j][LD];tr[165]=world.x[j][LE];tr[166]=step.next.x[j][LD];tr[167]=step.next.x[j][LE];
    tr[168]=detail.domestic[j];tr[169]=detail.external[j];tr[170]=detail.domestic_service[j];tr[171]=detail.external_service[j];
    tr[172]=step.B0[j];tr[173]=step.B[j];tr[174]=detail.central_budget[j];tr[175]=detail.autonomous_budget[j];
    tr[176]=step.J[j];tr[177]=step.O[j];tr[178]=detail.ordinary[j];tr[179]=gross_output;
   }
   for(int i=0;i<s.n;++i)s.k[i]=(1-p[DELTA])*s.k[i]+p[DELTA]*s.c[i];
   s.skill+=(1-s.skill)*p[RECOVERY];s.fear*=1-p[FEAR_DECAY];
   if(uniform(seed,path,t,j,4)>=m.c[PERSIST])climate[j]=1-climate[j];
  }
  world=step.next;
 }
 double first=years+1;int tied=0;
 for(int j=0;j<n;++j)first=std::min(first,metrics[j][HIT]);
 if(first<=years)for(int j=0;j<n;++j)tied+=metrics[j][HIT]==first;
 for(int j=0;j<n;++j){State&s=states[j];
  metrics[j][GDP_POTENTIAL]=output(world,j,years,m);metrics[j][WILL]=plan_sum[j]>0?actual_sum[j]/plan_sum[j]:0;
  metrics[j][R_AVG]/=years;metrics[j][R_END]=entrenched(s);metrics[j][SKILL]=s.skill;
  metrics[j][CAPTURE]=s.capture_ever;metrics[j][UNRETURNED]=s.active;metrics[j][TURNS]=s.turns;
  metrics[j][WIN]=tied&&metrics[j][HIT]==first?1./tied:0;
  if(!s.lag_done&&s.turns>0)metrics[j][LAG_CENSOR]+=1;
  if(s.age>=int(p[DURATION])){metrics[j][DUR_N]+=1;metrics[j][DUR_OK]+=s.duration_ok;}
  metrics[j][INTELLIGENCE]=std::log1p(world.x[j][D]/m.c[RESEARCH_SCALE]);
  for(int k: {TRUST_MEAN,ORACLE_SHARE,AUTONOMY_SHARE,ORACLE_ANY})metrics[j][k]/=years;
  for(int k=0;k<NM;++k)if(!std::isfinite(metrics[j][k]))return 309;
  std::copy(metrics[j],metrics[j]+NM,out+j*NM);
 }
 return 0;
}
} // namespace width

extern "C" int evaluate_v10_width(const double*profiles,int64_t count,int n,int paths,
 uint64_t seed,int workers,const double*params,const double*width_params,int actors,
 const double*weights,const double*trusts,const double*autonomy,const double*c,
 const double*country,const double*supply,const double*growth,const double*gridcap,
 const double*targets,int traced,double*out,double*trace) {
 if(n<2||n>3||actors<2||actors>20||paths<1||count<1||workers<1)return 400;
 width::WidthConfig spec{bool(width_params[0]),bool(width_params[5]),width_params[1],width_params[2],
  width_params[3],width_params[4],width_params[8],width_params[9],int(width_params[6]),int(width_params[7]),int(width_params[10]),int(width_params[11])};
 if(spec.exact_limit<2||spec.exact_limit>6||spec.samples<1||spec.coup_orderings<2||spec.floor<0||actors*spec.floor>=1||
  spec.quality<0||spec.quality>1||spec.eta<0||spec.eta>1||spec.persistence<0||spec.persistence>1||spec.correlation<0||spec.correlation>1||spec.selection_rate<0||
  spec.leader_perfect_country < -1 || spec.leader_perfect_country > 2 ||
  (spec.leader_perfect && spec.leader_perfect_country >= n))return 401;
 if(!spec.enabled&&actors!=4&&actors!=6)return 402;
 int years=int(params[v10::YEARS]);
 Model m{n,int(params[v10::HORIZON]),1,1,1,c,country,supply,growth,gridcap,targets,.97,
         params[v10::INFLUENCE],1.6,params[v10::GRANT_COST]};
 int status=0;
 #pragma omp parallel for num_threads(workers) schedule(static) reduction(max:status)
 for(int64_t index=0;index<count*paths;++index){
  int64_t profile=index/paths;int path=int(index%paths);
  double*tr=traced?trace+index*years*n*width::NT:nullptr;
  double*destination=out+index*n*width::NM;
  if(spec.enabled){
   status=std::max(status,width::run(profiles+profile*n*8,n,years,path,seed,m,params,spec,
     actors,weights,trusts,autonomy+profile*n,destination,tr));
  }else{
   double legacy_out[3*coalition::NM]{};std::vector<double> legacy_trace(traced?years*n*coalition::NT:0);
   int code=coalition::run(profiles+profile*n*8,n,years,path,seed,m,params,legacy_out,
     traced?legacy_trace.data():nullptr);status=std::max(status,code);
   for(int j=0;j<n;++j)std::copy(legacy_out+j*coalition::NM,legacy_out+(j+1)*coalition::NM,destination+j*width::NM);
   if(traced)for(int t=0;t<years;++t)for(int j=0;j<n;++j){
    const double*old=legacy_trace.data()+((size_t)t*n+j)*coalition::NT;double*now=tr+((size_t)t*n+j)*width::NT;
    std::copy(old,old+coalition::NT,now);
    for(int i=0;i<actors;++i){now[56+i]=i<3?old[9+i]:old[23+i-3];now[76+i]=i<3?old[12+i]:old[26+i-3];}
   }
  }
 }
 return status;
}
extern "C" int width_pivotal_weights(const double*c,int n,int leader,double support,
 int exact_limit,int samples,double*out) {
 if(n<2||n>20||leader<0||leader>=n||support<=0||support>1||exact_limit<2||exact_limit>6||samples<1)return 1;
 width::pivotal(c,n,leader,support,out,exact_limit,samples);return 0;
}
extern "C" int width_best_coalition(const double*c,int n,int proposer,double support,
 const double*u,double epsilon,double*out) {
 if(n<2||n>20||proposer<0||proposer>=n||support<=0||support>1)return 1;
 width::State state;state.n=n;std::copy(c,c+n,state.c);int mask=0;
 width::Vote vote=width::best_coalition(state,proposer,support,u,0,epsilon,mask);
 out[0]=vote.passed;out[1]=mask;out[2]=vote.support;return 0;
}
