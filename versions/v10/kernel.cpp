// v10 adds political state around the unchanged v9 fiscal/physical ledger.
// Forecasts are conditional technical scenarios, never future shock tape.
#include "../../solvers/project_kernel.cpp"
#include <vector>

namespace v10 {
constexpr int NM=24, NT=23;
enum Par { YEARS,HORIZON,LAMBDA,BETA,DELTA,SIGMA,INFLUENCE,OFFICE,EXPONENT,
 CHI,XI,FEAR_INC,FEAR_DECAY,RECOVERY,PURGE_SHARE,SHIFT,SPEED,GRANT_COST,
 RESIST_COST,AUTO_RETURN,EQUAL_INFO,ELECTIONS,PURGES,FORCED_TURNS,AI_TARGET,
 CATASTROPHE,OSS_THRESHOLD,OSS_DURATION,DURATION,VALUE_SCALE,TIE,SYMMETRIC,CONTROL_WEIGHT };
enum Metric { GDP_END,WILL,R_AVG,CAPTURE,UNRETURNED,PURGE_N,PURGE_OK,TURNS,
 WIN,HIT,CATA,SKILL,GRANTS,RESISTS,ELECTION_N,R_END,WASTE,LAG_OK,LAG_CENSOR,
 DUR_OK,DUR_N,OSS_YEAR,INTELLIGENCE,FISCAL_ERROR };
struct Rule { bool leader,purge;double q,a,qr;int tau,te,trigger; };
struct State {
 double c[3]{.5,.3,.2},k[3]{},alignment=0,skill=1,fear=0;
 int leader=0,holder=0,expiry=-1,donor=0,recipient=1,age=0,turns=0;
 double authority=0;bool captured=false,lag_done=false,duration_ok=true;
};
struct Choice { int mode=3;bool grant=false;double u[3]{}; };

inline uint64_t mix(uint64_t x) {
 x+=0x9e3779b97f4a7c15ULL;x=(x^(x>>30))*0xbf58476d1ce4e5b9ULL;
 x=(x^(x>>27))*0x94d049bb133111ebULL;return x^(x>>31);
}
inline double uniform(uint64_t seed,int path,int year,int country,int channel) {
 uint64_t key=seed^mix((uint64_t)path+0x100000001ULL)^mix((uint64_t)year+0x200000003ULL)
    ^mix((uint64_t)country+0x300000007ULL)^mix((uint64_t)channel+0x40000000bULL);
 return (mix(key)>>11)*0x1.0p-53;
}
inline double normal(uint64_t seed,int path,int year,int country,int channel) {
 double u=std::max(uniform(seed,path,year,country,2*channel+100),0x1.0p-53);
 double v=uniform(seed,path,year,country,2*channel+101);
 return std::sqrt(-2*std::log(u))*std::cos(6.2831853071795864769*v);
}
inline double annuity(double d,int h) { return d==1?double(h):-std::expm1(h*std::log(d))/(1-d); }
inline double entrenched(const State&s) { double r=0;for(int i=0;i<3;++i)r+=s.c[i]*s.k[i];return r; }
inline void weights(const State&s,const Rule&r,double *out) {
 bool one=r.leader||s.captured;
 for(int i=0;i<3;++i)out[i]=one?double(i==s.leader):(1-s.authority)*s.c[i]+s.authority*(i==s.holder);
}
inline double contest(double a,double b,double exponent) {
 if(a<=0)return 0;if(b<=0)return 1;
 return 1/(1+std::pow(b/a,exponent));
}
inline double hold_probability(const State&s,int i,double exponent) {
 double other=0;for(int j=0;j<3;++j)if(j!=i)other+=s.c[j]*(1+s.k[j]);
 return contest(s.c[i]*(1+s.k[i]),other,exponent);
}
inline int largest_other(const State&s,int excluded,int rotation) {
 int best=-1;for(int z=0;z<3;++z){int i=(rotation+z)%3;if(i!=excluded&&(best<0||s.c[i]>s.c[best]+1e-12))best=i;}return best;
}
inline void replace_leader(State&s,int next) {
 s.k[s.leader]=0;s.leader=next;s.holder=next;s.authority=0;s.expiry=-1;
}
inline void redistribute(State&s,int from,int to,double part) {
 double x=std::min(s.c[from]-.02,part*s.c[from]);x=std::max(0.,x);s.c[from]-=x;s.c[to]+=x;s.k[from]=0;
}
inline Rule rule_from(const double *x) { return Rule{bool(x[0]),bool(x[5]),x[1],x[2],x[4],int(x[3]),int(x[6]),int(x[7])}; }

// New usable investment is reduced by the explicit realignment fraction.
// Money is still spent; the unused portion is recorded as waste, never refunded.
inline int physical_step(const World&w,int t,const int*modes,const bool*a,const bool*ex,
 const double*fees,const double*pol,const Model&m,const double*alignment,const double*skill,
 Step&r,double*waste=nullptr) {
 int status=advance(w,t,modes,a,ex,fees,pol,m,r);if(status)return status;
 for(int j=0;j<m.n;++j){
  const double *v=m.country+j*FIELDS;double f=std::clamp(alignment[j],0.,1.);
  double ordinary=v[ORDINARY]*r.Y[j]*v[PPP];
  double extra=std::max(0.,r.next.x[j][K]-.96*w.x[j][K]-ordinary);
  r.next.x[j][K]-=(1-f)*extra;
  r.next.x[j][H]=.88*w.x[j][H]+f*(r.next.x[j][H]-.88*w.x[j][H]);
  r.next.x[j][E]=.95*w.x[j][E]+f*(r.next.x[j][E]-.95*w.x[j][E]);
  r.next.x[j][D]=w.x[j][D]+f*skill[j]*(r.next.x[j][D]-w.x[j][D]);
  r.next.x[j][F]=w.x[j][F]+f*skill[j]*(r.next.x[j][F]-w.x[j][F]);
  if(waste)waste[j]=(1-f)*r.J[j];
 }
 return 0;
}
inline int continuation10(World w,int year,int steps,const double*pol,const Model&m,
 const double*params,const double*alignment0,const double*skill0,double*pv) {
 double alignment[3],skill[3];std::copy(alignment0,alignment0+m.n,alignment);std::copy(skill0,skill0+m.n,skill);
 int modes[3]={1,1,1};bool yes[3]={true,true,true};double fees[3]={};
 for(int j=0;j<m.n;++j)pv[j]=0;double discount=1;
 for(int k=0;k<steps;++k){
  for(int j=0;j<m.n;++j){alignment[j]=std::min(1.,alignment[j]+params[SPEED]);skill[j]+=(1-skill[j])*params[RECOVERY];}
  Step r;int status=physical_step(w,year+k,modes,yes,yes,fees,pol,m,alignment,skill,r);if(status)return status;
  for(int j=0;j<m.n;++j)pv[j]+=discount*r.C[j];
  w=r.next;discount*=m.discount;
 }
 return 0;
}
inline int values10(const World&w,int year,int focal,const double*pol,const Model&m,
 const double*params,const State*states,const double*alpha,const double*execution,Valuation&v,const double*losses=nullptr) {
 double country[3*FIELDS];std::copy(m.country,m.country+m.n*FIELDS,country);
 if(losses)for(int j=0;j<m.n;++j)country[j*FIELDS+GDP]*=std::max(.01,1-losses[j]);
 Model current=m;current.country=country;
 int modes[3]={1,1,1};bool a[3]={true,true,true},ex[3]={true,true,true};double fees[3]={};
 double align[3],skill[3],pv[3];for(int j=0;j<m.n;++j){align[j]=std::min(1.,states[j].alignment+params[SPEED]);skill[j]=states[j].skill;}
 modes[focal]=3;a[focal]=ex[focal]=false;align[focal]=states[focal].alignment;
 Step pause;int status=physical_step(w,year,modes,a,ex,fees,pol,current,align,skill,pause);if(status)return status;
 if(continuation10(pause.next,year+1,m.horizon-1,pol,m,params,align,skill,pv))return 1;
 v.baseline=pause.C[focal]+m.discount*pv[focal];v.pause_cash=0;
 double fund=output(w,focal,year,m)*m.c[FUND];
 for(int mode=0;mode<3;++mode){
  modes[focal]=mode;v.cash[mode]=v.transfer[mode]=v.success[mode]=0;
  const double prob[3]={1-alpha[mode],alpha[mode]*(1-execution[mode]),alpha[mode]*execution[mode]};
  // The rejected and accepted-failed states differ only in current transfers.
  double fail_future=0;
  for(int b=0;b<3;++b){
   a[focal]=b>0;ex[focal]=b==2;align[focal]=std::min(1.,states[focal].alignment+(b==2?params[SPEED]:0));
   Step r;if(physical_step(w,year,modes,a,ex,fees,pol,current,align,skill,r))return 1;
   if(b!=1){if(continuation10(r.next,year+1,m.horizon-1,pol,m,params,align,skill,pv))return 1;fail_future=m.discount*pv[focal];}
   v.branch_pv[mode][b]=r.C[focal]+fail_future-v.baseline;
   v.branch_t[mode][b]=r.T[focal];v.branch_productive[mode][b]=r.productive[focal];
   v.cash[mode]+=prob[b]*v.branch_pv[mode][b]/fund;
   v.transfer[mode]+=prob[b]*r.T[focal]/fund;
   v.success[mode]+=prob[b]*r.productive[focal];
  }
 }
 return 0;
}
inline bool trigger(const State&s,const Rule&r,const World&w,int j,const Model&m,const double*p) {
 if(r.a==0||r.leader||s.captured||s.authority>0)return false;
 if(r.trigger==0)return s.c[s.donor]+p[TIE]>=*std::max_element(s.c,s.c+3);
 if(r.trigger==1){double move=std::min(p[SHIFT]*(1-s.alignment),std::max(0.,s.c[s.donor]-.02));
  return move>0&&2*move*(s.c[s.recipient]-s.c[s.donor]+move)<-p[TIE];}
 if(r.trigger==2)return near_threshold(w,j,m);
 double own=std::log1p(w.x[j][D]/m.c[RESEARCH_SCALE]);
 for(int k=0;k<m.n;++k)if(k!=j&&std::log1p(w.x[k][D]/m.c[RESEARCH_SCALE])>own+p[TIE])return true;
 return false;
}
inline void utilities(const State&s,const Rule&r,const Valuation&v,int mode,bool grant,
 const double*p,double discount,double noise,double*out) {
 State next=s;double progress=std::min(p[SPEED],1-s.alignment);
 double change=std::min(p[SHIFT]*progress,std::max(0.,s.c[s.donor]-.02));
 next.c[s.donor]-=change;next.c[s.recipient]+=change;
 double oldw[3],neww[3];weights(s,r,oldw);weights(next,r,neww);
 const double ann=annuity(discount,int(p[HORIZON]));
 int duration=r.tau?std::min(r.tau,int(p[HORIZON])):int(p[HORIZON]);
 double grant_ann=annuity(discount,duration);
 double sig=p[SIGMA]+(p[EQUAL_INFO]?0:s.fear);
 double cash=p[VALUE_SCALE]*v.cash[mode]+sig*noise;
 for(int i=0;i<3;++i){
  double power=v.success[mode]*(p[CONTROL_WEIGHT]*(next.c[i]-s.c[i])+(1-p[CONTROL_WEIGHT])*(neww[i]-oldw[i]))*ann;
  double expected_control=s.c[i]+v.success[mode]*(next.c[i]-s.c[i]);
  if(grant)power+=(1-p[CONTROL_WEIGHT])*r.a*(double(i==s.leader)-expected_control)*grant_ann;
  double career=v.success[mode]*(hold_probability(next,i,p[EXPONENT])-hold_probability(s,i,p[EXPONENT]));
  // Entrenchment raises the compensation needed for a control loser.
  double lost=(change>0&&i==s.donor)?1+s.k[i]:1;
  if(power<0)power*=lost;if(career<0)career*=lost;
  out[i]=s.c[i]*(cash-(grant?p[GRANT_COST]:0))+
         (double(i==s.donor)-s.c[i])*v.transfer[mode]+p[INFLUENCE]*power+p[OFFICE]*career;
 }
}
inline Choice choose(const State&s,const Rule&r,const Valuation&v,const double*p,double discount,
 double noise,bool can_grant,int rotation) {
 Choice best;double w[3];weights(s,r,w);bool single=r.leader||s.captured;
 int proposer=single?s.leader:rotation%3;
 for(int grant=0;grant<=int(can_grant);++grant)for(int mode=0;mode<3;++mode){
  double u[3];utilities(s,r,v,mode,grant,p,discount,noise,u);
  double yes=0;for(int i=0;i<3;++i)if(u[i]>=-p[TIE])yes+=w[i];
  bool feasible=single?u[s.leader]>=-p[TIE]:yes+p[TIE]>=r.q;
  // Status quo first; then no new delegation; then low action ID on ties.
  if(feasible&&u[proposer]>best.u[proposer]+p[TIE]){
   best.mode=mode;best.grant=grant;std::copy(u,u+3,best.u);
  }
 }
 return best;
}
inline void after_purge(State&s,int target,bool success,const double*p) {
 int old=s.leader;
 if(success){redistribute(s,target,old,p[PURGE_SHARE]);s.skill*=1-p[XI];s.fear+=p[FEAR_INC];}
 else {redistribute(s,old,target,p[PURGE_SHARE]);replace_leader(s,target);}
}
inline double political_shift(const State&from,const State&to,const Rule&r,int i,const double*p,double discount) {
 double a[3],b[3];weights(from,r,a);weights(to,r,b);
 // Control has private value even under sole formal decision rights.
 return p[INFLUENCE]*annuity(discount,int(p[HORIZON]))*(p[CONTROL_WEIGHT]*(to.c[i]-from.c[i])+(1-p[CONTROL_WEIGHT])*(b[i]-a[i]))+
   p[OFFICE]*(hold_probability(to,i,p[EXPONENT])-hold_probability(from,i,p[EXPONENT]));
}
inline int purge_action(const State&s,const Rule&r,const Valuation&v,const double*p,double discount,
 double noise,bool can_grant,int rotation,const World&w,int year,int focal,const State*observed,
 const double*pol,const Model&m,const double*alpha,int climate,const double*losses) {
 if(!r.purge||!p[PURGES])return -1;
 Choice base=choose(s,r,v,p,discount,noise,can_grant,rotation);double best=base.u[s.leader];int target=-1;
 for(int j=0;j<3;++j)if(j!=s.leader&&s.c[j]>.020000001){
  State yes=s,no=s;after_purge(yes,j,true,p);after_purge(no,j,false,p);
  State yesstates[3],nostates[3];std::copy(observed,observed+m.n,yesstates);std::copy(observed,observed+m.n,nostates);
  yesstates[focal]=yes;nostates[focal]=no;double branchloss[3];std::copy(losses,losses+m.n,branchloss);branchloss[focal]+=p[CHI];
  double ey[3],en[3];
  for(int mode=0;mode<3;++mode){
    double ry=yes.alignment<1-p[TIE]?yes.c[yes.donor]*yes.k[yes.donor]:0;
    double rn=no.alignment<1-p[TIE]?no.c[no.donor]*no.k[no.donor]:0;
    ey[mode]=m.c[EXEC0+climate*3+mode]*std::exp(-p[BETA]*ry);
    en[mode]=m.c[EXEC0+climate*3+mode]*std::exp(-p[BETA]*rn);
  }
  Valuation vy,vn;
  if(values10(w,year,focal,pol,m,p,yesstates,alpha,ey,vy,branchloss)||
     values10(w,year,focal,pol,m,p,nostates,alpha,en,vn,branchloss))return -2;
  Choice cy=choose(yes,r,vy,p,discount,noise,trigger(yes,r,w,focal,m,p),rotation);
  Choice cn=choose(no,r,vn,p,discount,noise,trigger(no,r,w,focal,m,p),rotation);
  double prob=contest(s.c[s.leader],s.c[j]*(1+s.k[j]),p[EXPONENT]);
  double fund=output(w,focal,year,m)*m.c[FUND];
  double costy=s.c[s.leader]*(vy.baseline-v.baseline)/fund;
  double costn=s.c[s.leader]*(vn.baseline-v.baseline)/fund;
  double val=prob*(cy.u[s.leader]+political_shift(s,yes,r,s.leader,p,discount)+costy)+
      (1-prob)*(cn.u[s.leader]+political_shift(s,no,r,s.leader,p,discount)+costn);
  if(val>best+p[TIE]){best=val;target=j;}
 }
 return target;
}
// A statutory return/recall is contested, except in the explicit auto-return control.
inline void end_authority(State&s,const Rule&r,const double*p,double discount,double fund_fraction,double draw,
 double*metric,double&loss,int rotation) {
 if(s.authority<=0||s.captured)return;
 if(p[AUTO_RETURN]){s.authority=0;s.expiry=-1;return;}
 int h=s.holder;double prob=hold_probability(s,h,p[EXPONENT]);
 double ann=annuity(discount,int(p[HORIZON]));
 double gain=p[INFLUENCE]*(1-p[CONTROL_WEIGHT])*(1-s.c[h])*ann+p[OFFICE];
 double fail=p[INFLUENCE]*s.c[h]*(p[CONTROL_WEIGHT]*p[PURGE_SHARE]+1-p[CONTROL_WEIGHT])*ann+p[OFFICE];
 double expected=prob*gain-(1-prob)*fail-s.c[h]*p[RESIST_COST]/fund_fraction;
 if(expected<=p[TIE]){s.authority=0;s.expiry=-1;return;}
 metric[RESISTS]+=1;loss+=p[RESIST_COST];
 if(draw<prob){s.captured=true;s.leader=h;s.authority=1;s.expiry=-1;metric[CAPTURE]=1;}
 else {int next=largest_other(s,h,rotation);redistribute(s,h,next,p[PURGE_SHARE]);replace_leader(s,next);}
}

inline int run(const double*profile,int n,int paths,int years,int path,uint64_t seed,
 const Model&m,const double*p,double*out,double*trace) {
 World world{};State states[3];Rule rules[3];int climate[3],oss_streak[3]{};
 double sums[3][NM]{},plan_sum[3]{},actual_sum[3]{},peak[3]{};
 double pol[24]{};for(int j=0;j<n;++j)pol[j*8+4]=1; // same fixed domestic financing
 for(int j=0;j<n;++j){
  const double*v=m.country+j*FIELDS;world.x[j][K]=v[K0];world.x[j][H]=v[HINIT];world.x[j][E]=v[EINIT];world.x[j][F]=1;
  rules[j]=rule_from(profile+j*8);climate[j]=uniform(seed,path,0,j,11)<.5;
  sums[j][HIT]=years+1;sums[j][OSS_YEAR]=years+1;peak[j]=v[GDP];
  int pair=int(uniform(seed,path,0,j,12)*6);states[j].donor=pair/2;
  states[j].recipient=(states[j].donor+1+pair%2)%3;
 }
 for(int t=0;t<years;++t){
  double losses[3]{},fees[3]{},alpha[3][3]{},execute[3][3]{},align[3]{},skills[3]{};
  bool changed[3]{},purged[3]{},accepted[3]{},executed[3]{};int modes[3]{3,3,3};
  Valuation vals[3];Choice choices[3];
  for(int j=0;j<n;++j){
   State&s=states[j];const Rule&r=rules[j];
   bool turn=false;
   if(t>0){
    if(p[FORCED_TURNS]>=0){int k=int(p[FORCED_TURNS]);for(int z=1;z<=k;++z)if(t==z*years/(k+1))turn=true;}
    else turn=uniform(seed,path,t,j,0)<-std::expm1(-p[LAMBDA]);
   }
   if(turn){
    if(!s.lag_done)sums[j][LAG_CENSOR]+=1;
    if(s.age>=int(p[DURATION])){sums[j][DUR_N]+=1;sums[j][DUR_OK]+=s.duration_ok;}
    // Alternate the previous winner into the donor position: the article's second turn.
    s.donor=s.recipient;s.recipient=(s.donor+1+int(uniform(seed,path,t,j,1)*2))%3;
    s.alignment=0;s.age=0;s.lag_done=false;s.duration_ok=true;s.turns++;changed[j]=true;
   }
   bool election=p[ELECTIONS]&&r.te>0&&t>0&&t%r.te==0&&!s.captured;
   bool expiry=s.authority>0&&s.expiry>=0&&t>=s.expiry;
   bool recall=false;
   if(r.qr>0&&!s.captured&&(s.authority>0||r.leader)){
    // Other groups all lose decision rights; no renormalization of their control.
    double opposition=1-s.c[s.authority>0?s.holder:s.leader];
    recall=opposition+p[TIE]>=r.qr&&s.age>0;
   }
   int leader_before=s.leader;
   if((expiry||recall||election)&&s.authority>0)
     end_authority(s,r,p,m.discount,m.c[FUND],uniform(seed,path,t,j,8),sums[j],losses[j],t%3);
   if(!s.captured&&s.leader==leader_before&&(election||(recall&&r.leader&&s.authority==0))){
    int next=largest_other(s,s.leader,t%3);replace_leader(s,next);sums[j][ELECTION_N]+=1;
    if(!p[EQUAL_INFO])s.fear*=.5;
   }
   for(int mode=0;mode<3;++mode){
    alpha[j][mode]=m.c[ALPHA0+climate[j]*3+mode];
    double resistance=s.alignment<1-p[TIE]?s.c[s.donor]*s.k[s.donor]:0;
    execute[j][mode]=m.c[EXEC0+climate[j]*3+mode]*std::exp(-p[BETA]*resistance);
   }
  }
  // Every country makes its current decision from the same pre-action world.
  State observed[3];std::copy(states,states+n,observed);
  double observed_losses[3];std::copy(losses,losses+n,observed_losses);
  for(int j=0;j<n;++j){
   if(values10(world,t,j,pol,m,p,observed,alpha[j],execute[j],vals[j],observed_losses))return 10;
   State&s=states[j];const Rule&r=rules[j];double noise=normal(seed,path,t,j,20);
   bool grant=trigger(s,r,world,j,m,p);
   int target=purge_action(s,r,vals[j],p,m.discount,noise,grant,t%3,world,t,j,observed,pol,m,alpha[j],climate[j],observed_losses);
   if(target==-2)return 17;
   if(target>=0){
    double success=contest(s.c[s.leader],s.c[target]*(1+s.k[target]),p[EXPONENT]);
    bool won=uniform(seed,path,t,j,30+target)<success;
    after_purge(s,target,won,p);sums[j][PURGE_N]+=1;sums[j][PURGE_OK]+=won;
    losses[j]+=p[CHI];purged[j]=true;
    // Recompute the same observed technical project after the known purge outcome.
    for(int mode=0;mode<3;++mode){double resistance=s.alignment<1-p[TIE]?s.c[s.donor]*s.k[s.donor]:0;
      execute[j][mode]=m.c[EXEC0+climate[j]*3+mode]*std::exp(-p[BETA]*resistance);}
    State conditional[3];std::copy(observed,observed+n,conditional);conditional[j]=s;
    double conditional_losses[3];std::copy(observed_losses,observed_losses+n,conditional_losses);conditional_losses[j]=losses[j];
    if(values10(world,t,j,pol,m,p,conditional,alpha[j],execute[j],vals[j],conditional_losses))return 11;
    grant=trigger(s,r,world,j,m,p);
   }
   choices[j]=choose(s,r,vals[j],p,m.discount,noise,grant,t%3);
   modes[j]=choices[j].mode;
   if(choices[j].grant){
    s.authority=r.a;s.holder=s.leader;s.expiry=r.tau?t+r.tau:-1;fees[j]+=p[GRANT_COST];sums[j][GRANTS]+=1;
   }
   if(modes[j]!=3){accepted[j]=uniform(seed,path,t,j,2)<alpha[j][modes[j]];
    executed[j]=accepted[j]&&uniform(seed,path,t,j,3)<execute[j][modes[j]];}
  }
  // A purge/counter-coup destroys current output once, then affects future capital
  // only through that year's smaller investment. No permanent hidden GDP multiplier.
  double country[3*FIELDS];std::copy(m.country,m.country+n*FIELDS,country);
  for(int j=0;j<n;++j)country[j*FIELDS+GDP]*=std::max(.01,1-losses[j]);
  Model realized=m;realized.country=country;
  Step funding;if(advance(world,t,modes,accepted,executed,fees,pol,realized,funding))return 18;
  for(int j=0;j<n;++j){State&s=states[j];
   double progress=funding.productive[j]?std::min(p[SPEED],1-s.alignment):0;
   double move=std::min(p[SHIFT]*progress,std::max(0.,s.c[s.donor]-.02));
   s.c[s.donor]-=move;s.c[s.recipient]+=move;s.alignment+=progress;
   align[j]=s.alignment;skills[j]=s.skill;
  }
  int ideal_modes[3]={1,1,1};bool yes[3]={true,true,true};double nofees[3]{};Step ideal;
  if(advance(world,t,ideal_modes,yes,yes,nofees,pol,m,ideal))return 12;
  Step step;double wasted[3]{};
  if(physical_step(world,t,modes,accepted,executed,fees,pol,realized,align,skills,step,wasted))return 13;
  for(int j=0;j<n;++j){
   State&s=states[j];s.age++;
   if(!s.lag_done&&s.alignment>=.8-p[TIE]){s.lag_done=true;sums[j][LAG_OK]+=1;}
   double scheduled=std::min(1.,s.age*p[SPEED]);
   double plan=ideal.J[j]*scheduled,actual=step.J[j]*s.alignment;
   plan_sum[j]+=plan;actual_sum[j]+=std::min(actual,plan);
   double wannual=plan>0?std::min(actual,plan)/plan:0;
   // Duration is a distinct metric: the mobilized course continues for four years.
   if(s.age<=int(p[DURATION])&&(!executed[j]))s.duration_ok=false;
   double R=entrenched(s);sums[j][R_AVG]+=R;
   oss_streak[j]=R>=p[OSS_THRESHOLD]?oss_streak[j]+1:0;
   if(oss_streak[j]>=int(p[OSS_DURATION])&&sums[j][OSS_YEAR]>years)
     sums[j][OSS_YEAR]=t+2-int(p[OSS_DURATION]);
   peak[j]=std::max(peak[j],step.Y[j]);
   if(step.Y[j]<(1-p[CATASTROPHE])*peak[j])sums[j][CATA]=1;
   sums[j][WASTE]+=wasted[j];
   double ne=step.next.x[j][LE]-(1-m.c[AMORT])*world.x[j][LE];
   double se=(m.c[AMORT]+m.c[RE])*world.x[j][LE];
   double residual=step.Y[j]+ne-se-step.C[j]-country[j*FIELDS+ORDINARY]*step.Y[j]-step.O[j]-step.J[j];
   sums[j][FISCAL_ERROR]=std::max(sums[j][FISCAL_ERROR],std::abs(residual)/std::max(1.,step.Y[j]));
   double intelligence=std::log1p(step.next.x[j][D]/m.c[RESEARCH_SCALE]);
   if(intelligence>=p[AI_TARGET]&&sums[j][HIT]>years)sums[j][HIT]=t+1;
   if(trace){double*tr=trace+((size_t)t*n+j)*NT;
    tr[0]=step.Y[j];tr[1]=wannual;tr[2]=R;tr[3]=s.alignment;tr[4]=s.captured;tr[5]=s.leader;
    tr[6]=s.authority>0&&!s.captured;tr[7]=purged[j];tr[8]=changed[j];
    for(int i=0;i<3;++i){tr[9+i]=s.c[i];tr[12+i]=s.k[i];}
    tr[15]=s.skill;tr[16]=p[SIGMA]+(p[EQUAL_INFO]?0:s.fear);tr[17]=modes[j];tr[18]=s.age;
    tr[19]=actual;tr[20]=plan;tr[21]=sums[j][HIT];tr[22]=s.duration_ok;
   }
   double total=0;for(int i=0;i<3;++i){total+=s.c[i];if(s.c[i]<0||s.k[i]<0||s.k[i]>1)return 14;}
   if(std::abs(total-1)>1e-10)return 15;
   for(int i=0;i<3;++i)s.k[i]=(1-p[DELTA])*s.k[i]+p[DELTA]*s.c[i];
   s.skill+=(1-s.skill)*p[RECOVERY];s.fear*=1-p[FEAR_DECAY];
   if(uniform(seed,path,t,j,4)>=m.c[PERSIST])climate[j]=1-climate[j];
  }
  world=step.next;
 }
 double first=years+1;int tied=0;
 for(int j=0;j<n;++j)first=std::min(first,sums[j][HIT]);
 if(first<=years)for(int j=0;j<n;++j)tied+=sums[j][HIT]==first;
 for(int j=0;j<n;++j){
  State&s=states[j];sums[j][GDP_END]=output(world,j,years,m);sums[j][WILL]=plan_sum[j]>0?actual_sum[j]/plan_sum[j]:0;
  sums[j][R_AVG]/=years;sums[j][R_END]=entrenched(s);sums[j][SKILL]=s.skill;
  sums[j][CAPTURE]=s.captured;sums[j][UNRETURNED]=s.captured||s.authority>0;sums[j][TURNS]=s.turns;
  sums[j][WIN]=tied>0&&sums[j][HIT]==first?1./tied:0;
  if(!s.lag_done)sums[j][LAG_CENSOR]+=1;
  if(s.age>=int(p[DURATION])){sums[j][DUR_N]+=1;sums[j][DUR_OK]+=s.duration_ok;}
  sums[j][INTELLIGENCE]=std::log1p(world.x[j][D]/m.c[RESEARCH_SCALE]);
  for(int k=0;k<NM;++k)if(!std::isfinite(sums[j][k]))return 16;
  std::copy(sums[j],sums[j]+NM,out+j*NM);
 }
 return 0;
}
}
extern "C" int evaluate_v10(const double*profiles,int64_t count,int n,int paths,uint64_t seed,
 int workers,const double*params,const double*c,const double*country,const double*supply,
 const double*growth,const double*gridcap,const double*targets,int traced,double*out,double*trace){
 int years=int(params[v10::YEARS]);
 Model m{n,int(params[v10::HORIZON]),1,1,1,c,country,supply,growth,gridcap,targets,.97,
       params[v10::INFLUENCE],1.6,params[v10::GRANT_COST]};
 int status=0;
 #pragma omp parallel for num_threads(workers) schedule(static) reduction(max:status)
 for(int64_t index=0;index<count*paths;++index){
  int64_t profile=index/paths;int path=int(index%paths);
  double*tr=traced?trace+index*years*n*v10::NT:nullptr;
  status=std::max(status,v10::run(profiles+profile*n*8,n,paths,years,path,seed,m,params,out+index*n*v10::NM,tr));
 }
 return status;
}
