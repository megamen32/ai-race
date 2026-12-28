// Stage F generic physical ledger; max 256 economic actors.
// Derived from the frozen source files listed below. No political simulator is
// imported. Default fiscal, market, depreciation, preinvestment research, and
// frontier formulas retain source operation order. Changes: array capacity,
// observable diagnostics, optional explicit cost rates, and generic ABI.
#if defined(__clang__)
#pragma clang fp contract(off)
#elif defined(__GNUC__)
#pragma GCC optimize ("fp-contract=off")
#endif
// solvers/project_kernel.cpp SHA256 40202a5b9d650cd3f43c6e7201afe94f8b94c23cdb9452dba49366c59d381410
// versions/v10/kernel.cpp SHA256 8bdfdf4f251e1cdcb00b37d73e1686b2061326691acfb1439d42a3e3795d4f9b
// versions/v10_coalition/kernel.cpp SHA256 5015c87d9fb0c6fb6f9a585e082840b0b9b5684f7069fc056ea4bce629e64984
#include "physics.h"
// v9 project valuation and realized economy.
// Pure macro steps are shared by counterfactual and realized transitions.
// The technical forecast never receives a random tape. Historical kernels stay frozen.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <array>
namespace {
constexpr int NMAX=256, FIELDS=10, METRICS=12, DYNAMIC_METRICS=15;
enum Const { FUND, COMP, SWITCH, INERTIA, RD, RE, AMORT, PERSIST, DEBTCAP,
  RESEARCH_COST, RESEARCH_FRAC, RESEARCH_SCALE, FLOOR, JUMP0, JUMP1, JUMP2,
  OVER0, OVER1, OVER2, ALPHA0, EXEC0=25 };
enum Field { GDP, PPP, K0, HINIT, EINIT, EC, ACCESS, EXTACCESS, ORDINARY, POWER };
struct Tables {
    int S,P; const int8_t *choices; const int32_t *transitions;
    const double *cdf; const int32_t *initial;
    int memory=1; const double *rule_fees=nullptr; const int32_t *rule_changed=nullptr;
};
inline double demand(double p,const double *w,const double *a,const double *cap,
                     const double *ec,int n) {
    double sum=0;
    for(int j=0;j<n;++j) sum+=std::min(cap[j],std::min(w[j]/p,a[j]/(p+ec[j])));
    return sum;
}
// Identical 36-step market bracket as the original model. If the floor
// clears, all 36 decisions would lower hi; shortcut that common case.
// At equal local prices, try a quadratic active-set root and validate the
// two adjacent dyadic grid points. Otherwise retain all 36 original steps.
inline double market(int n,const double *w,const double *a,const double *cap,
                      const double *ec,double supply,double floor,int analytic) {
    double total=0; for(int j=0;j<n;++j) total+=w[j];
    double hi0=std::max(floor,total/supply);
    if(hi0==floor) return floor;
    if(demand(floor,w,a,cap,ec,n)<=supply)
        return floor+std::ldexp(hi0-floor,-36);
    bool equal=true;for(int j=1;j<n;++j) equal=equal&&(ec[j]==ec[0]);
    if(analytic && equal) {
        const double e=ec[0], units=68719476736.0, span=hi0-floor;
        double l=floor,h=hi0;
        for(int iter=0;iter<5;++iter) {
            double mid=(l+h)*.5,A=0,B=0,C=0;
            for(int j=0;j<n;++j) {
                double d1=w[j]/mid,d2=a[j]/(mid+e);
                if(cap[j]<=d1 && cap[j]<=d2) C+=cap[j];
                else if(d1<=d2) B+=w[j];
                else A+=a[j];
            }
            double T=supply-C;
            if(T>1e-13*supply) {
                double b=T*e-A-B;
                double disc=std::sqrt(b*b+4*T*B*e);
                double root=b<0 ? (-b+disc)/(2*T) :
                   (b+disc>0 ? (2*B*e)/(b+disc) : 0.);
                if(std::isfinite(root)&&root>=floor&&root<=hi0) {
                    double idx=std::ceil((root-floor)/span*units);
                    for(int delta=-1;delta<=1;++delta) {
                        double k=idx+delta;
                        if(k<1||k>units)continue;
                        double p=floor+span*(k/units), q=floor+span*((k-1)/units);
                        if(demand(q,w,a,cap,ec,n)>supply &&
                           demand(p,w,a,cap,ec,n)<=supply) return p;
                    }
                }
            }
            if(demand(mid,w,a,cap,ec,n)>supply)l=mid;else h=mid;
        }
    }
    double lo=floor,hi=hi0;
    for(int k=0;k<36;++k) {
        double mid=(lo+hi)*.5;
        if(demand(mid,w,a,cap,ec,n)>supply)lo=mid;else hi=mid;
    }
    return hi;
}
constexpr int PMETRICS=27;
enum Stock { K, H, E, D, F, LD, LE };
struct World { double x[NMAX][7]; int previous[NMAX]; };
struct Model {
    int n,horizon,forecast_credit,analytic,valuation;
    const double *c,*country,*supply,*growth,*gridcap,*targets;
    double discount,influence,roi,rule_cost;
    const double *overhead_override=nullptr,*comp_override=nullptr;
    const double *pre_overhead_rate=nullptr,*pre_comp_rate=nullptr,*pre_fee_rate=nullptr;
};
struct Political {
    int G,S,P,initial;
    const int8_t *selectors,*ballots;
    const int32_t *transitions,*project_pairs;
    const double *cdf,*weights,*coordinator,*authorities,*power;
};
struct Step {
    World next;
    double Y[NMAX],C[NMAX],T[NMAX],J[NMAX],B[NMAX],B0[NMAX],O[NMAX],fee[NMAX];
    bool productive[NMAX],near[NMAX];
    double chips[NMAX],domestic[NMAX],external[NMAX],service[NMAX],ordinary_spend[NMAX],work[NMAX],energy[NMAX];
    double pre_overhead[NMAX],pre_transfer[NMAX],pre_fee[NMAX];
    double price=0.,quantity=0.,ledger_error=0.;
};
struct Valuation {
    double cash[3],transfer[3],success[3],branch_pv[3][3],branch_t[3][3],branch_productive[3][3],baseline,pause_cash;
};
inline double output(const World &w,int j,int t,const Model &m) {
    const double *v=m.country+j*FIELDS;
    return v[GDP]*std::pow(w.x[j][K]/v[K0],.65)*w.x[j][F]*m.growth[t];
}
inline bool near_threshold(const World &w,int j,const Model &m) {
    double remaining=std::numeric_limits<double>::infinity();
    for(int k=0;k<3;++k)if(w.x[j][D]<m.targets[k]){remaining=m.targets[k]-w.x[j][D];break;}
    return remaining<=4*std::min(w.x[j][H],w.x[j][E])*m.c[RESEARCH_FRAC];
}
inline int advance(const World &w,int t,const int *modes,const bool *accepted_input,
                   const bool *executed_input,const double *fees,const double *pol,
                   const Model &m,Step &r) {
    const int n=m.n;const double *c=m.c;
    r.next=w;r.ledger_error=0.;
    int mode[NMAX];bool pause[NMAX],accepted[NMAX],executed[NMAX];
    double ordinary[NMAX],pd[NMAX],pe[NMAX],sd[NMAX],se[NMAX],nd[NMAX],ne[NMAX];
    double pool=0,ext=0,ec[NMAX];
    for(int j=0;j<n;++j) {
        const double *v=m.country+j*FIELDS,*p=pol+j*8;
        pause[j]=modes[j]==3;mode[j]=pause[j]?w.previous[j]:modes[j];
        accepted[j]=accepted_input[j]&&!pause[j];executed[j]=executed_input[j]&&accepted[j];
        r.Y[j]=output(w,j,t,m);r.B0[j]=c[FUND]*r.Y[j];ordinary[j]=v[ORDINARY]*r.Y[j];
        r.near[j]=near_threshold(w,j,m);
        double request=std::clamp(p[4]+p[5]*r.near[j],0.,2.)*r.B0[j];
        pd[j]=c[AMORT]*w.x[j][LD];pe[j]=c[AMORT]*w.x[j][LE];
        sd[j]=pd[j]+c[RD]*w.x[j][LD];se[j]=pe[j]+c[RE]*w.x[j][LE];
        double room=std::max(c[DEBTCAP]*r.Y[j]-(w.x[j][LD]-pd[j]+w.x[j][LE]-pe[j]),0.);
        double loan=std::min(request,room)*executed[j];
        nd[j]=std::min(loan*(1-p[6]),r.B0[j]);
        ne[j]=std::min(loan*p[6],r.B0[j]*v[EXTACCESS]);
        pool+=r.B0[j];ext+=ne[j];ec[j]=v[EC];
    }
    pool*=.5;double ratio=std::min(1.,ext>0?pool/ext:1.);
    double W[NMAX],H0[NMAX],E0[NMAX],Ecap[NMAX],a[NMAX],cap[NMAX];
    for(int j=0;j<n;++j) {
        const double *v=m.country+j*FIELDS;ne[j]*=ratio;
        r.B[j]=r.B0[j]+nd[j]+ne[j]-sd[j]-se[j];
        // Parent obligations are funded before the local vote and new credit.
        const double unborrowed=std::max(r.B0[j]-sd[j]-se[j],0.);
        r.pre_fee[j]=std::min(unborrowed,m.pre_fee_rate?m.pre_fee_rate[j]*r.B0[j]:0.);
        // Debt service -> parent fee -> parent overhead/compensation -> local
        // installed fee -> local project. Country grants cannot reduce the
        // already passed parent's transfer, and no parent term can borrow.
        double pre_available=std::max(unborrowed-r.pre_fee[j],0.);
        r.pre_overhead[j]=std::min(pre_available,m.pre_overhead_rate?m.pre_overhead_rate[j]*r.B0[j]:0.);
        pre_available=std::max(pre_available-r.pre_overhead[j],0.);
        r.pre_transfer[j]=std::min(pre_available,m.pre_comp_rate?m.pre_comp_rate[j]*r.B0[j]:0.);
        const double local_unborrowed=std::max(pre_available-r.pre_transfer[j],0.);
        r.fee[j]=r.pre_fee[j]+std::min(local_unborrowed,fees[j]*r.B0[j]);
        const double local_budget=std::max(r.B[j]-r.pre_fee[j]-r.pre_overhead[j]-r.pre_transfer[j],0.);
        double overhead=(m.overhead_override&&m.overhead_override[j]>=0)?m.overhead_override[j]:(c[OVER0+mode[j]]+c[SWITCH]*(mode[j]!=w.previous[j]));
        double execution=pause[j]?0.:overhead*r.B0[j];
        r.O[j]=std::min(r.B[j]-r.pre_transfer[j],r.fee[j]+r.pre_overhead[j]+execution);
        double comp=(m.comp_override&&m.comp_override[j]>=0)?m.comp_override[j]:(mode[j]==1?c[COMP]:0.);
        r.T[j]=r.pre_transfer[j]+accepted[j]*std::min(comp*local_budget,std::max(r.B[j]-r.O[j]-r.pre_transfer[j],0.));
        r.J[j]=executed[j]*std::max(r.B[j]-r.O[j]-r.T[j],0.);
        double refund=r.B[j]-r.O[j]-r.T[j]-r.J[j];
        r.C[j]=r.Y[j]-ordinary[j]-r.B0[j]-nd[j]+sd[j]+r.T[j]+refund;
        r.next.x[j][LD]+=nd[j]-pd[j];r.next.x[j][LE]+=ne[j]-pe[j];
        if(r.B[j]<-1e-9||r.C[j]<0||(r.next.x[j][LD]+r.next.x[j][LE])/r.Y[j]>c[DEBTCAP]+1e-8
          ||!std::isfinite(r.C[j])||std::abs(r.Y[j]+ne[j]-se[j]-r.C[j]-ordinary[j]-r.O[j]-r.J[j])>1e-7*std::max(1.,r.Y[j]))return 1;
        r.domestic[j]=nd[j];r.external[j]=ne[j];r.service[j]=se[j];r.ordinary_spend[j]=ordinary[j];
        r.ledger_error=std::max(r.ledger_error,std::abs(r.Y[j]+ne[j]-se[j]-r.C[j]-ordinary[j]-r.O[j]-r.J[j])/std::max(1.,r.Y[j]));
        W[j]=.40*r.J[j];H0[j]=.88*w.x[j][H];E0[j]=.95*w.x[j][E];
        Ecap[j]=std::max(E0[j],m.gridcap[(size_t)t*n+j]);
        a[j]=std::max(W[j]+ec[j]*(E0[j]-H0[j]),0.);
        cap[j]=std::min(v[ACCESS]*m.supply[t],std::max(Ecap[j]-H0[j],0.));
    }
    double price=market(n,W,a,cap,ec,m.supply[t],c[FLOOR],m.analytic),qsum=0.;
    for(int j=0;j<n;++j) {
        const double *v=m.country+j*FIELDS;
        double Q=std::min(cap[j],std::min(W[j]/price,a[j]/(price+ec[j])));qsum+=Q;
        r.chips[j]=Q;double chip=Q*price;
        double energy=std::min(std::max(W[j]-chip,0.),std::max(Ecap[j]-E0[j],0.)*ec[j]);
        double work=std::min(.15*r.J[j]*v[PPP]/c[RESEARCH_COST],std::min(w.x[j][H],w.x[j][E])*c[RESEARCH_FRAC]);
        r.work[j]=work;r.energy[j]=energy;double research=work*c[RESEARCH_COST]/v[PPP];
        double I=std::log1p(w.x[j][D]/c[RESEARCH_SCALE]),frontier=1+.1*I;
        for(int k=0;k<3;++k)frontier+=c[JUMP0+k]*(I>=k+1.);
        double adopt=frontier>w.x[j][F]+1e-12?.15*r.J[j]:0.;
        double extra=r.J[j]-chip-energy-research-adopt;
        if(extra<-1e-7)return 1;
        r.next.x[j][K]=.96*w.x[j][K]+(ordinary[j]+extra)*v[PPP];
        r.next.x[j][H]=H0[j]+Q;r.next.x[j][E]=E0[j]+energy/ec[j];r.next.x[j][D]+=work;
        r.next.x[j][F]+=(frontier-w.x[j][F])*(-std::expm1(-20*adopt/r.Y[j]));
        r.next.previous[j]=mode[j];
        r.productive[j]=executed[j]&&r.J[j]>0&&(extra>0||work>0||Q>0||energy>0);
    }
    r.price=price;r.quantity=qsum;return qsum-m.supply[t]>1e-7?1:0;
}

// Exact v10 physical_step alignment transform, applied to an already computed
// funding step so each world transition clears its common market only once.
inline void apply_alignment(const World&w,const Model&m,const double*alignment,
                            const double*skill,Step&r,double*waste=nullptr) {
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
}

inline World read_world(int n,const double*stocks,const int*previous) {
 World w{};
 for(int j=0;j<n;++j){std::copy(stocks+j*7,stocks+j*7+7,w.x[j]);w.previous[j]=previous[j];}
 return w;
}

inline Model make_model(int n,int horizon,double discount,const double*c,
 const double*country,const double*supply,const double*growth,const double*gridcap,
 const double*targets) {
 return Model{n,horizon,1,0,1,c,country,supply,growth,gridcap,targets,discount,1.,1.6,0.};
}

inline int continuation_f(World world,int year,int steps,const double*pol,const Model&m,
 double speed,double recovery,const double*alignment0,const double*skill0,double*pv) {
 double alignment[NMAX],skill[NMAX],fees[NMAX]{};int modes[NMAX];bool yes[NMAX];
 for(int j=0;j<m.n;++j){alignment[j]=alignment0[j];skill[j]=skill0[j];modes[j]=1;yes[j]=true;pv[j]=0.;}
 double discount=1.;
 for(int k=0;k<steps;++k){
  Step step;int status=advance(world,year+k,modes,yes,yes,fees,pol,m,step);if(status)return status;
  for(int j=0;j<m.n;++j){
   if(step.productive[j])alignment[j]=std::min(1.,alignment[j]+speed);
   skill[j]+=(1-skill[j])*recovery;
  }
  apply_alignment(world,m,alignment,skill,step);
  for(int j=0;j<m.n;++j)pv[j]+=discount*step.C[j];
  world=step.next;discount*=m.discount;
 }
 return 0;
}
} // private physical implementation

extern "C" int f_physical_step(int n,int year,const double*c,const double*country,
 const double*supply,const double*growth,const double*gridcap,const double*targets,
 const double*policy,const double*stocks,const int*previous,const int*modes,
 const unsigned char*accepted,const unsigned char*executed,const double*fees,
 const double*align,const double*skill,const double*overhead_rate,const double*comp_rate,
 const double*pre_overhead_rate,const double*pre_comp_rate,const double*pre_fee_rate,
 double*next_stocks,int*next_previous,double*rows,double*summary) {
 if(n<1||n>NMAX||year<0)return 9;
 Model m=make_model(n,12,.97,c,country,supply,growth,gridcap,targets);
 m.overhead_override=overhead_rate;m.comp_override=comp_rate;
 m.pre_overhead_rate=pre_overhead_rate;m.pre_comp_rate=pre_comp_rate;m.pre_fee_rate=pre_fee_rate;
 World world=read_world(n,stocks,previous);bool a[NMAX],ex[NMAX];
 for(int j=0;j<n;++j){a[j]=bool(accepted[j]);ex[j]=bool(executed[j]);}
 Step step;int status=advance(world,year,modes,a,ex,fees,policy,m,step);if(status)return status;
 double waste[NMAX];apply_alignment(world,m,align,skill,step,waste);
 for(int j=0;j<n;++j){
  std::copy(step.next.x[j],step.next.x[j]+7,next_stocks+j*7);next_previous[j]=step.next.previous[j];
  double row[21]={step.Y[j],step.C[j],step.T[j],step.J[j],step.B[j],step.B0[j],step.O[j],step.fee[j],
   waste[j],step.chips[j],double(step.productive[j]),double(step.near[j]),step.domestic[j],step.external[j],
   step.service[j],step.ordinary_spend[j],step.work[j],step.energy[j],step.pre_overhead[j],step.pre_transfer[j],step.pre_fee[j]};
  std::copy(row,row+21,rows+j*21);
 }
 summary[0]=step.price;summary[1]=supply[year];summary[2]=step.quantity;summary[3]=step.ledger_error;
 return 0;
}

extern "C" int f_physical_continuation(int n,int year,int steps,double discount,
 double speed,double recovery,const double*c,const double*country,const double*supply,
 const double*growth,const double*gridcap,const double*targets,const double*policy,
 const double*stocks,const int*previous,const double*align,const double*skill,double*pv) {
 if(n<1||n>NMAX||year<0||steps<0)return 9;
 Model m=make_model(n,steps,discount,c,country,supply,growth,gridcap,targets);
 return continuation_f(read_world(n,stocks,previous),year,steps,policy,m,speed,recovery,align,skill,pv);
}

extern "C" int f_physical_values_delivery(int n,int year,int horizon,int focal,int grant,
 double discount,double speed,double recovery,double grant_cost,const double*c,
 const double*country,const double*supply,const double*growth,const double*gridcap,
 const double*targets,const double*policy,const double*stocks,const int*previous,
 const double*alignment0,const double*skill0,double delivery,double*out) {
 if(n<1||n>NMAX||year<0||horizon<1||focal<0||focal>=n||!std::isfinite(delivery)||delivery<0||delivery>1)return 9;
 Model m=make_model(n,horizon,discount,c,country,supply,growth,gridcap,targets);
 World world=read_world(n,stocks,previous);
 int modes[NMAX];bool accepted[NMAX],executed[NMAX];double fees[NMAX]{},align[NMAX],skill[NMAX],pv[NMAX];
 for(int j=0;j<n;++j){modes[j]=1;accepted[j]=executed[j]=true;align[j]=alignment0[j];skill[j]=skill0[j];}
 modes[focal]=3;accepted[focal]=executed[focal]=false;
 Step pause;int status=advance(world,year,modes,accepted,executed,fees,policy,m,pause);if(status)return status;
 for(int j=0;j<n;++j)if(pause.productive[j])align[j]=std::min(1.,alignment0[j]+speed);
 apply_alignment(world,m,align,skill,pause);
 if(continuation_f(pause.next,year+1,horizon-1,policy,m,speed,recovery,align,skill,pv))return 1;
 double baseline=pause.C[focal]+discount*pv[focal];
 out[18]=baseline;out[19]=pause.B0[focal];
 fees[focal]=grant?grant_cost:0.;
 for(int mode=0;mode<3;++mode){
  modes[focal]=mode;accepted[focal]=true;
  for(int branch=0;branch<2;++branch){
   executed[focal]=branch==1;Step step;
   if(advance(world,year,modes,accepted,executed,fees,policy,m,step))return 1;
   align[focal]=std::min(1.,alignment0[focal]+(step.productive[focal]?speed:0.));
   double course_alignment=align[focal];
   // Child delivery changes only realized current productive investment.
   // Budgets remain spent; continuation retains normal political course memory.
   if(branch==1)align[focal]*=delivery;
   apply_alignment(world,m,align,skill,step);
   align[focal]=course_alignment;
   if(continuation_f(step.next,year+1,horizon-1,policy,m,speed,recovery,align,skill,pv))return 1;
   int idx=mode*2+branch;
   out[idx]=step.C[focal]+discount*pv[focal]-baseline;
   out[6+idx]=step.T[focal];out[12+idx]=double(step.productive[focal]);
  }
 }
 return 0;
}

extern "C" int f_physical_values(int n,int year,int horizon,int focal,int grant,
 double discount,double speed,double recovery,double grant_cost,const double*c,
 const double*country,const double*supply,const double*growth,const double*gridcap,
 const double*targets,const double*policy,const double*stocks,const int*previous,
 const double*alignment0,const double*skill0,double*out) {
 return f_physical_values_delivery(n,year,horizon,focal,grant,discount,speed,recovery,
  grant_cost,c,country,supply,growth,gridcap,targets,policy,stocks,previous,alignment0,skill0,1.,out);
}
