// Isolated coalition revision. Included v10 code supplies only fiscal/physical
// primitives, technical continuation, and indexed CRN; its run() is not used.
#include "../v10/kernel.cpp"
#include <array>

namespace coalition {
using namespace v10;
constexpr int ACTORS=6, NM=28, NT=56;
constexpr int GDP_POTENTIAL=24,GDP_CUMULATIVE=25,POWER_LOSS=26,PURGE_LOSS=27;
constexpr int GROUPS=CONTROL_WEIGHT+1, COMP_ENABLED=GROUPS+1;
constexpr double FLOOR=.1, SUPPORT_EPS=1e-12;
struct Rule { double s,r,se; bool purge; int te,tau,trigger,compensation; };
struct State {
 double c[ACTORS]{},k[ACTORS]{},alignment=0,skill=1,fear=0;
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
inline void initialize(State&s,int groups) {
 s.n=groups+1;
 const double four[4]={.3,.3,.2,.2},six[6]={.3,.2,.2,.1,.1,.1};
 for(int i=0;i<s.n;++i)s.c[i]=groups==3?four[i]:six[i];
}
inline double entrenched(const State&s) {
 double z=0;for(int i=0;i<s.n;++i)z+=s.c[i]*s.k[i];return z;
}
inline void pivotal(const double*c,int n,int leader,double support,double*out) {
 const int all=1<<n;double sum[64]{};unsigned char value[64]{};
 for(int mask=1;mask<all;++mask){int b=__builtin_ctz((unsigned)mask);
  sum[mask]=sum[mask&(mask-1)]+c[b];
  value[mask]=bool(mask&(1<<leader))&&sum[mask]+SUPPORT_EPS>=support;
 }
 const double fac[7]={1,1,2,6,24,120,720};
 std::fill(out,out+n,0.);
 for(int i=0;i<n;++i)for(int mask=0;mask<all;++mask)if(!(mask&(1<<i))){
  int z=__builtin_popcount((unsigned)mask);
  out[i]+=fac[z]*fac[n-z-1]/fac[n]*int(value[mask|(1<<i)]-value[mask]);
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
 // Utilities contain no membership reward. Only a strictly willing actor can
 // be pivotal. Enumerating all invited masks therefore solves the finite game.
 Vote best;int best_count=ACTORS+1;invited=0;
 for(int mask=0;mask<(1<<s.n);++mask){
  if(mask&(1<<proposer))continue;
  int count=__builtin_popcount((unsigned)mask);if(count>=best_count)continue;
  double possible=s.c[proposer];bool bad=false;
  for(int i=0;i<s.n;++i)if(mask&(1<<i)){
   if(u[i]<=eps){bad=true;break;}possible+=s.c[i];}
  if(bad||possible+SUPPORT_EPS<required)continue;
  Vote v=endorse(s,proposer,required,mask,u,rotation,eps);
  if(v.passed){best=v;invited=mask;best_count=count;}
 }
 return best;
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
 double ordinary[ACTORS],current[ACTORS];pivotal(s.c,s.n,s.leader,r.s,ordinary);
 double total=annuity(discount,int(p[HORIZON])),emergency=0;
 if(s.active){pivotal(s.c,s.n,s.leader,r.se,current);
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
 if(!p[EQUAL_INFO])s.fear*=.5;
}
inline void redistribute(State&s,int from,int to,double part) {
 double move=std::max(0.,std::min(s.c[from]-FLOOR,part*s.c[from]));
 s.c[from]-=move;s.c[to]+=move;s.k[from]=0;
}
inline double control_move(const State&s,const double*p) {
 return std::max(0.,std::min(p[SHIFT]*std::min(p[SPEED],1-s.alignment),s.c[s.donor]-FLOOR));
}
inline State progressed(State s,const double*p) {
 double move=control_move(s,p);s.c[s.donor]-=move;s.c[s.recipient]+=move;
 s.alignment=std::min(1.,s.alignment+p[SPEED]);return s;
}
inline bool trigger(const State&s,const Rule&r,const World&w,int j,const Model&m,const double*p) {
 if(!r.se||s.active)return false;
 if(r.trigger==0)return s.c[s.donor]+SUPPORT_EPS>=*std::max_element(s.c,s.c+s.n);
 if(r.trigger==1)return near_threshold(w,j,m);
 double own=std::log1p(w.x[j][D]/m.c[RESEARCH_SCALE]);
 for(int k=0;k<m.n;++k)if(k!=j&&std::log1p(w.x[k][D]/m.c[RESEARCH_SCALE])>own+p[TIE])return true;
 return false;
}

// Every proposal uses a paused-current baseline and deterministic technical
// continuation. There are no future oracle/noise/political draws in forecasts.
// Fees are included in actual current branches, including their investment cost.
inline int technical_continuation(World world,int year,int steps,const State*states,
 const double*pol,const Model&m,const double*p,const double*alignment0,const double*skill0,double*pv) {
 double alignment[3],skill[3];std::copy(alignment0,alignment0+m.n,alignment);std::copy(skill0,skill0+m.n,skill);
 int modes[3];bool yes[3]={true,true,true};double fees[3]{};double discount=1;
 for(int j=0;j<m.n;++j){pv[j]=0;modes[j]=states[j].compensation?1:0;}
 for(int k=0;k<steps;++k){
  Step funding;if(advance(world,year+k,modes,yes,yes,fees,pol,m,funding))return 1;
  for(int j=0;j<m.n;++j){
   if(funding.productive[j])alignment[j]=std::min(1.,alignment[j]+p[SPEED]);
   skill[j]+=(1-skill[j])*p[RECOVERY];}
  Step step;if(physical_step(world,year+k,modes,yes,yes,fees,pol,m,alignment,skill,step))return 1;
  for(int j=0;j<m.n;++j)pv[j]+=discount*step.C[j];
  world=step.next;discount*=m.discount;
 }
 return 0;
}
inline int project_values(const World&w,int year,int focal,const State*states,bool grant,
 const double*pol,const Model&m,const double*p,Valuation&v) {
 int modes[3];bool yes[3]={true,true,true},ex[3]={true,true,true};double fees[3]{};
 double align[3],skill[3],pv[3];
 for(int j=0;j<m.n;++j){modes[j]=states[j].compensation?1:0;align[j]=states[j].alignment;skill[j]=states[j].skill;}
 modes[focal]=3;yes[focal]=ex[focal]=false;align[focal]=states[focal].alignment;
 Step initial_funding;if(advance(w,year,modes,yes,ex,fees,pol,m,initial_funding))return 1;
 for(int j=0;j<m.n;++j)if(initial_funding.productive[j])align[j]=std::min(1.,states[j].alignment+p[SPEED]);
 Step pause;if(physical_step(w,year,modes,yes,ex,fees,pol,m,align,skill,pause))return 1;
 if(technical_continuation(pause.next,year+1,m.horizon-1,states,pol,m,p,align,skill,pv))return 1;
 v.baseline=pause.C[focal]+m.discount*pv[focal];v.pause_cash=0;
 fees[focal]=grant?p[GRANT_COST]:0;
 for(int mode=0;mode<3;++mode){
  modes[focal]=mode;yes[focal]=true;
  for(int branch=1;branch<=2;++branch){
   ex[focal]=branch==2;Step fund;
   if(advance(w,year,modes,yes,ex,fees,pol,m,fund))return 1;
   align[focal]=std::min(1.,states[focal].alignment+(fund.productive[focal]?p[SPEED]:0));
   Step step;if(physical_step(w,year,modes,yes,ex,fees,pol,m,align,skill,step))return 1;
   if(technical_continuation(step.next,year+1,m.horizon-1,states,pol,m,p,align,skill,pv))return 1;
   v.branch_pv[mode][branch]=step.C[focal]+m.discount*pv[focal]-v.baseline;
   v.branch_t[mode][branch]=step.T[focal];v.branch_productive[mode][branch]=step.productive[focal];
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
inline void utilities(const State&s,const Rule&r,const Valuation&v,int mode,int target,
 bool grant,double execution,int year,double fund,const double*p,double discount,
 const double*noise,double*out) {
 State failed=s,next=progressed(s,p);
 if(grant){failed.active=next.active=true;failed.expiry=next.expiry=r.tau?year+r.tau:-1;}
 double success=execution*double(v.branch_productive[mode][2]);
 double cash=p[VALUE_SCALE]*((1-execution)*v.branch_pv[mode][1]+execution*v.branch_pv[mode][2])/fund;
 double transfer=((1-execution)*v.branch_t[mode][1]+execution*v.branch_t[mode][2])/fund;
 double a[ACTORS],b[ACTORS],z[ACTORS];
 influence_value(s,r,year,p,discount,z);influence_value(failed,r,year,p,discount,a);influence_value(next,r,year,p,discount,b);
 for(int i=0;i<s.n;++i){
  double power=(1-success)*a[i]+success*b[i]-z[i];
  double career=(1-success)*office_probability(failed,i,p[EXPONENT])+success*office_probability(next,i,p[EXPONENT])-office_probability(s,i,p[EXPONENT]);
  if(i==s.donor&&control_move(s,p)>SUPPORT_EPS){if(power<0)power*=1+s.k[i];if(career<0)career*=1+s.k[i];}
  double sig=p[SIGMA]+(p[EQUAL_INFO]?0:s.fear);
  out[i]=s.c[i]*(cash+sig*noise[i])+(double(i==target)-s.c[i])*transfer+p[INFLUENCE]*power+p[OFFICE]*career;
 }
}
inline Choice choose(const State&s,const Rule&r,const Valuation*values,bool can_grant,
 int year,double fund,int climate,const Model&m,const double*p,const double*noise,int rotation) {
 Choice best;
 for(int grant=0;grant<=int(can_grant);++grant)for(int mode=0;mode<3;++mode){
  if(mode==1&&!s.compensation)continue;
  int last=mode==1?s.n:1;
  for(int q=0;q<last;++q){int target=mode==1?q:-1;
   bool compensated=donor_compensated(s,values[grant],mode,target,fund,p,m.discount);
   double execution=execution_probability(s,mode,compensated,climate,m,p),u[ACTORS];
   utilities(s,r,values[grant],mode,target,grant,execution,year,fund,p,m.discount,noise,u);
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
 double align[3],skill[3],pv[3];for(int j=0;j<m.n;++j){
  align[j]=j==focal?own.alignment:states[j].alignment;skill[j]=j==focal?own.skill:states[j].skill;}
 if(technical_continuation(w,year+1,std::max(0,m.horizon-1),states,pol,m,p,align,skill,pv))return 1;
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
  int chosen=0;double best=p[TIE],chosen_probability=0;
  for(int mask=0;mask<(1<<s.n);++mask){
   if(!(mask&(1<<candidate))||(mask&(1<<s.leader)))continue;
   State yes=s,no=s;int old=s.leader;
   redistribute(yes,old,candidate,p[PURGE_SHARE]);replace(yes,candidate,p);
   redistribute(no,candidate,old,p[PURGE_SHARE]);
   double uy[ACTORS],un[ACTORS],u[ACTORS];political_delta(s,yes,r,year+1,p,m.discount,uy);political_delta(s,no,r,year+1,p,m.discount,un);
   double support=0;for(int i=0;i<s.n;++i)if(mask&(1<<i))support+=s.c[i]*(1+s.k[i]);
   double probability=contest(support,s.c[old]*(1+s.k[old]),p[EXPONENT]);
   bool willing=true;for(int i=0;i<s.n;++i){
    u[i]=probability*uy[i]+(1-probability)*un[i]-s.c[i]*p[RESIST_COST]/m.c[FUND];
    if((mask&(1<<i))&&u[i]<=p[TIE])willing=false;}
   if(willing&&u[candidate]>best){best=u[candidate];chosen=mask;chosen_probability=probability;}
  }
  if(chosen){
   log.coup=true;log.cost+=p[RESIST_COST];int old=s.leader;
   if(draw<chosen_probability){redistribute(s,old,candidate,p[PURGE_SHARE]);replace(s,candidate,p);return true;}
   redistribute(s,candidate,old,p[PURGE_SHARE]);return false;
  }
 }
 return false;
}

inline int run(const double*profile,int n,int years,int path,uint64_t seed,const Model&m,
 const double*p,double*out,double*trace) {
 World world{};State states[3];Rule rules[3];int climate[3],oss_streak[3]{};
 double metrics[3][NM]{},plan_sum[3]{},actual_sum[3]{},peak[3]{},pol[24]{};
 for(int j=0;j<n;++j){
  pol[j*8+4]=1;const double*v=m.country+j*FIELDS;
  world.x[j][K]=v[K0];world.x[j][H]=v[HINIT];world.x[j][E]=v[EINIT];world.x[j][F]=1;
  initialize(states[j],int(p[GROUPS]));rules[j]=rule_from(profile+j*8);
  states[j].compensation=rules[j].compensation?rules[j].compensation>0:bool(p[COMP_ENABLED]);
  climate[j]=uniform(seed,path,0,j,11)<.5;metrics[j][HIT]=years+1;metrics[j][OSS_YEAR]=years+1;peak[j]=v[GDP];
  State&s=states[j];int pair=int(uniform(seed,path,0,j,12)*s.n*(s.n-1));
  s.donor=pair/(s.n-1);s.recipient=(s.donor+1+pair%(s.n-1))%s.n;
 }
 for(int t=0;t<years;++t){
  int modes[3]={3,3,3};bool accepted[3]{},executed[3]{},changed[3]{};
  double fees[3]{},align[3]{},skills[3]{},vote_threshold[3]{};
  Choice choices[3];PowerLog power[3];
  for(int j=0;j<n;++j){State&s=states[j];bool turn=false;
   if(t>0){if(p[FORCED_TURNS]>=0){int k=int(p[FORCED_TURNS]);
     for(int z=1;z<=k;++z)if(t==z*years/(k+1))turn=true;}
    else turn=uniform(seed,path,t,j,0)<-std::expm1(-p[LAMBDA]);}
   if(turn){
    if(!s.lag_done&&s.turns>0)metrics[j][LAG_CENSOR]+=1;
    if(s.age>=int(p[DURATION])){metrics[j][DUR_N]+=1;metrics[j][DUR_OK]+=s.duration_ok;}
    s.donor=s.recipient;s.recipient=(s.donor+1+int(uniform(seed,path,t,j,1)*(s.n-1)))%s.n;
    s.alignment=0;s.age=0;s.lag_done=false;s.duration_ok=true;s.turns++;changed[j]=true;
   }
  }
  State observed[3];std::copy(states,states+n,observed);
  for(int j=0;j<n;++j){State&s=states[j];const Rule&r=rules[j];Valuation vals[2];
   bool can_grant=trigger(s,r,world,j,m,p);
   if(project_values(world,t,j,observed,false,pol,m,p,vals[0]))return 101;
   if(can_grant&&project_values(world,t,j,observed,true,pol,m,p,vals[1]))return 102;
   double noise[ACTORS];for(int i=0;i<s.n;++i)noise[i]=normal(seed,path,t,j,20+i);
   vote_threshold[j]=threshold(s,r);
   choices[j]=choose(s,r,vals,can_grant,t,output(world,j,t,m)*m.c[FUND],climate[j],m,p,noise,t%s.n);
   const Choice&choice=choices[j];modes[j]=choice.mode;accepted[j]=choice.mode!=3;
   if(choice.grant){s.active=true;s.expiry=r.tau?t+r.tau:-1;fees[j]=p[GRANT_COST];metrics[j][GRANTS]+=1;}
   executed[j]=accepted[j]&&uniform(seed,path,t,j,3)<choice.execution;
  }
  Step funding;if(advance(world,t,modes,accepted,executed,fees,pol,m,funding))return 103;
  for(int j=0;j<n;++j){if(funding.productive[j])states[j]=progressed(states[j],p);
   align[j]=states[j].alignment;skills[j]=states[j].skill;}
  int ideal_modes[3]={1,1,1};bool yes[3]={true,true,true};double nofees[3]{};Step ideal;
  if(advance(world,t,ideal_modes,yes,yes,nofees,pol,m,ideal))return 104;
  Step step;double wasted[3]{};
  if(physical_step(world,t,modes,accepted,executed,fees,pol,m,align,skills,step,wasted))return 105;
  // Power actions are subsequent to this year's project and investment. Their
  // one-off destruction comes out of current output/consumption, not retroactive
  // project execution. Both sides of the accounting identity lose the same sum.
  State power_observed[3];std::copy(states,states+n,power_observed);
  for(int j=0;j<n;++j){State&s=states[j];const Rule&r=rules[j];int old=s.leader;
   int target=choose_purge(s,r,t,j,power_observed,step.next,step,pol,m,p);
   if(target==-2)return 106;
   if(target>=0){double probability=contest(s.c[s.leader],s.c[target]*(1+s.k[target]),p[EXPONENT]);
    bool won=uniform(seed,path,t,j,30+target)<probability;
    purge_branch(s,target,won,p);power[j].purge_target=target;power[j].purge_success=won;
    power[j].cost+=p[CHI];metrics[j][PURGE_N]+=1;metrics[j][PURGE_OK]+=won;
   }
   if(s.leader==old)expire(s,r,t,p,m,uniform(seed,path,t,j,8),
     step.C[j]/step.Y[j]-power[j].cost,power[j],metrics[j],t%s.n);
   if(s.leader==old){bool election=p[ELECTIONS]&&r.te&&(t+1)%r.te==0;
    bool removed=legal_challenge(s,r,t,p,m,election,power[j],t%s.n);
    if(!removed)coup_challenge(s,r,t,p,m,uniform(seed,path,t,j,40),
       step.C[j]/step.Y[j]-power[j].cost,power[j],t%s.n);
   }
   if(s.leader!=old)metrics[j][ELECTION_N]+=1;
   double destruction=step.Y[j]*power[j].cost;
   metrics[j][POWER_LOSS]+=destruction;
   if(power[j].purge_target>=0)metrics[j][PURGE_LOSS]+=step.Y[j]*p[CHI];
   step.Y[j]-=destruction;step.C[j]-=destruction;
   metrics[j][GDP_END]=step.Y[j];metrics[j][GDP_CUMULATIVE]+=step.Y[j];
   s.age++;
   if(!s.lag_done&&s.alignment>=.8-p[TIE]){s.lag_done=true;if(s.turns>0)metrics[j][LAG_OK]+=1;}
   double scheduled=std::min(1.,s.age*p[SPEED]),plan=ideal.J[j]*scheduled,actual=step.J[j]*s.alignment;
   plan_sum[j]+=plan;actual_sum[j]+=std::min(actual,plan);
   double wannual=plan>0?std::min(actual,plan)/plan:0;
   if(s.age<=int(p[DURATION])&&!funding.productive[j])s.duration_ok=false;
   double R=entrenched(s);metrics[j][R_AVG]+=R;
   double maximum_R=std::pow(1-(s.n-1)*FLOOR,2)+(s.n-1)*FLOOR*FLOOR;
   oss_streak[j]=R/maximum_R>=p[OSS_THRESHOLD]?oss_streak[j]+1:0;
   if(oss_streak[j]>=int(p[OSS_DURATION])&&metrics[j][OSS_YEAR]>years)
    metrics[j][OSS_YEAR]=t+2-int(p[OSS_DURATION]);
   peak[j]=std::max(peak[j],step.Y[j]);if(step.Y[j]<(1-p[CATASTROPHE])*peak[j])metrics[j][CATA]=1;
   metrics[j][WASTE]+=wasted[j];
   double external=step.next.x[j][LE]-(1-m.c[AMORT])*world.x[j][LE];
   double service=(m.c[AMORT]+m.c[RE])*world.x[j][LE];
   double residual=step.Y[j]+external-service-step.C[j]-m.country[j*FIELDS+ORDINARY]*funding.Y[j]-step.O[j]-step.J[j];
   metrics[j][FISCAL_ERROR]=std::max(metrics[j][FISCAL_ERROR],std::abs(residual)/std::max(1.,funding.Y[j]));
   double intelligence=std::log1p(step.next.x[j][D]/m.c[RESEARCH_SCALE]);
   if(intelligence>=p[AI_TARGET]&&metrics[j][HIT]>years)metrics[j][HIT]=t+1;
   if(trace){double*tr=trace+((size_t)t*n+j)*NT;
    tr[0]=step.Y[j];tr[1]=wannual;tr[2]=R;tr[3]=s.alignment;tr[4]=s.captured;tr[5]=s.leader;
    tr[6]=s.active&&!s.captured;tr[7]=power[j].purge_target>=0;tr[8]=changed[j];
    for(int i=0;i<3;++i){tr[9+i]=s.c[i];tr[12+i]=s.k[i];}
    tr[15]=s.skill;tr[16]=p[SIGMA]+(p[EQUAL_INFO]?0:s.fear);tr[17]=modes[j];tr[18]=s.age;
    tr[19]=actual;tr[20]=plan;tr[21]=metrics[j][HIT];tr[22]=s.duration_ok;
    for(int i=3;i<ACTORS;++i){tr[23+i-3]=s.c[i];tr[26+i-3]=s.k[i];}
    tr[29]=vote_threshold[j];tr[30]=choices[j].coalition;tr[31]=choices[j].accepted;
    tr[32]=choices[j].target;tr[33]=choices[j].compensated;tr[34]=choices[j].execution;
    tr[35]=accepted[j];tr[36]=executed[j];tr[37]=power[j].purge_target;tr[38]=power[j].purge_success;
    tr[39]=power[j].cost;tr[40]=old;tr[41]=s.capture_ever;tr[42]=s.expiry;tr[43]=step.C[j];
    tr[44]=power[j].coup;tr[45]=power[j].vote;tr[46]=power[j].vote_support;tr[47]=choices[j].grant;
    tr[48]=choices[j].support;tr[49]=observed[j].leader;
    for(int i=0;i<ACTORS;++i)tr[50+i]=observed[j].c[i];
   }
   double total=0;for(int i=0;i<s.n;++i){total+=s.c[i];
    if(s.c[i]<FLOOR-1e-10||s.k[i]<0||s.k[i]>1||step.C[j]<-1e-8)return 107;}
   if(std::abs(total-1)>1e-10)return 108;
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
  for(int k=0;k<NM;++k)if(!std::isfinite(metrics[j][k]))return 109;
  std::copy(metrics[j],metrics[j]+NM,out+j*NM);
 }
 return 0;
}
}

extern "C" int evaluate_v10_coalition(const double*profiles,int64_t count,int n,int paths,uint64_t seed,
 int workers,const double*params,const double*c,const double*country,const double*supply,
 const double*growth,const double*gridcap,const double*targets,int traced,double*out,double*trace) {
 int years=int(params[v10::YEARS]);
 Model m{n,int(params[v10::HORIZON]),1,1,1,c,country,supply,growth,gridcap,targets,.97,
         params[v10::INFLUENCE],1.6,params[v10::GRANT_COST]};
 int status=0;
 #pragma omp parallel for num_threads(workers) schedule(static) reduction(max:status)
 for(int64_t index=0;index<count*paths;++index){
  int64_t profile=index/paths;int path=int(index%paths);
  double*tr=traced?trace+index*years*n*coalition::NT:nullptr;
  status=std::max(status,coalition::run(profiles+profile*n*8,n,years,path,seed,m,params,out+index*n*coalition::NM,tr));
 }
 return status;
}
extern "C" int coalition_pivotal_weights(const double*c,int n,int leader,double support,double*out) {
 if((n!=4&&n!=6)||leader<0||leader>=n||support<=0||support>1)return 1;
 coalition::pivotal(c,n,leader,support,out);return 0;
}
extern "C" int coalition_endorsement(const double*c,int n,int proposer,double support,int mask,
 int rotation,const double*u,double epsilon) {
 coalition::State state;state.n=n;std::copy(c,c+n,state.c);
 coalition::Vote v=coalition::endorse(state,proposer,support,mask,u,rotation,epsilon);
 return v.passed?v.accepted:-v.accepted-1;
}
