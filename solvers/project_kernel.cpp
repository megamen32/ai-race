// v9 project valuation and realized economy.
// Pure macro steps are shared by counterfactual and realized transitions.
// The technical forecast never receives a random tape. Historical kernels stay frozen.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <array>
#include <vector>
namespace {
constexpr int NMAX=3, FIELDS=10, METRICS=12, DYNAMIC_METRICS=15;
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
};
using VoteRefiner=int (*)(int,int,int,int,int,int,const double*,const double*,const double*);
struct Political {
    int G,S,P,initial;
    const int8_t *selectors,*ballots;
    const int32_t *transitions,*project_pairs;
    const double *cdf,*weights,*coordinator,*authorities,*power;
    int grid;
    const int32_t *units;
    const double *gain_lower,*gain_upper;
    VoteRefiner refine;
};
struct Step {
    World next;
    double Y[NMAX],C[NMAX],T[NMAX],J[NMAX],B[NMAX],B0[NMAX],O[NMAX],fee[NMAX];
    double external_borrowing[NMAX],external_service[NMAX];
    bool productive[NMAX],near[NMAX];
};
struct Valuation {
    double cash[3],transfer[3],success[3],branch_pv[3][3],branch_t[3][3],branch_productive[3][3],baseline,pause_cash;
    double pause_transfer=0.;
};
struct CompensatedSum {
    double total=0.,correction=0.;
    void add(double value) {
        const double updated=total+value;
        correction+=std::abs(total)>=std::abs(value)?(total-updated)+value:(value-updated)+total;
        total=updated;
    }
    double value() const {return total+correction;}
};
inline double event_mixture(double rejected,double failed,double succeeded,double acceptance,double execution) {
    return rejected+acceptance*((failed-rejected)+execution*(succeeded-failed));
}
inline bool same_world(const World &a,const World &b,int n) {
    for(int j=0;j<n;++j) {
        if(a.previous[j]!=b.previous[j])return false;
        for(int k=0;k<7;++k)if(a.x[j][k]!=b.x[j][k])return false;
    }
    return true;
}
inline double cash_difference(const Step &a,const Step &b,int j,const Model &m) {
    CompensatedSum result;
    result.add((1-m.country[j*FIELDS+ORDINARY])*(a.Y[j]-b.Y[j]));
    result.add(a.external_borrowing[j]-b.external_borrowing[j]);
    result.add(b.external_service[j]-a.external_service[j]);
    result.add(b.O[j]-a.O[j]);result.add(b.J[j]-a.J[j]);
    return result.value();
}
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
    r.next=w;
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
        // The installed rule is funded before the vote and new credit.
        const double unborrowed=std::max(r.B0[j]-sd[j]-se[j],0.);
        r.fee[j]=std::min(unborrowed,fees[j]*r.B0[j]);
        double execution=pause[j]?0.:(c[OVER0+mode[j]]+c[SWITCH]*(mode[j]!=w.previous[j]))*r.B0[j];
        r.O[j]=std::min(r.B[j],r.fee[j]+execution);
        r.T[j]=accepted[j]*(mode[j]==1)*std::min(c[COMP]*r.B[j],std::max(r.B[j]-r.O[j],0.));
        r.J[j]=executed[j]*std::max(r.B[j]-r.O[j]-r.T[j],0.);
        // National transfers and domestic borrowing cancel algebraically.
        // A purely distributive transfer cannot alter aggregate consumption.
        r.C[j]=r.Y[j]-ordinary[j]+ne[j]-se[j]-r.O[j]-r.J[j];
        r.external_borrowing[j]=ne[j];r.external_service[j]=se[j];
        r.next.x[j][LD]+=nd[j]-pd[j];r.next.x[j][LE]+=ne[j]-pe[j];
        if(r.B[j]<-1e-9||r.C[j]<0||(r.next.x[j][LD]+r.next.x[j][LE])/r.Y[j]>c[DEBTCAP]+1e-8
          ||!std::isfinite(r.C[j])||std::abs(r.Y[j]+ne[j]-se[j]-r.C[j]-ordinary[j]-r.O[j]-r.J[j])>1e-7*std::max(1.,r.Y[j]))return 1;
        W[j]=.40*r.J[j];H0[j]=.88*w.x[j][H];E0[j]=.95*w.x[j][E];
        Ecap[j]=std::max(E0[j],m.gridcap[(size_t)t*n+j]);
        a[j]=std::max(W[j]+ec[j]*(E0[j]-H0[j]),0.);
        cap[j]=std::min(v[ACCESS]*m.supply[t],std::max(Ecap[j]-H0[j],0.));
    }
    double price=market(n,W,a,cap,ec,m.supply[t],c[FLOOR],m.analytic),qsum=0.;
    for(int j=0;j<n;++j) {
        const double *v=m.country+j*FIELDS;
        double Q=std::min(cap[j],std::min(W[j]/price,a[j]/(price+ec[j])));qsum+=Q;
        double chip=Q*price;
        double energy=std::min(std::max(W[j]-chip,0.),std::max(Ecap[j]-E0[j],0.)*ec[j]);
        double work=std::min(.15*r.J[j]*v[PPP]/c[RESEARCH_COST],std::min(w.x[j][H],w.x[j][E])*c[RESEARCH_FRAC]);
        double research=work*c[RESEARCH_COST]/v[PPP];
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
    return qsum-m.supply[t]>1e-7?1:0;
}
inline int continuation(World state,int year,int steps,const double *pol,const Model &m,double *pv) {
    double p[NMAX*8];std::copy(pol,pol+m.n*8,p);
    if(!m.forecast_credit)for(int j=0;j<m.n;++j)p[j*8+4]=p[j*8+5]=0.;
    int modes[NMAX]={1,1,1};bool yes[NMAX]={true,true,true};double fees[NMAX]={};
    for(int j=0;j<m.n;++j)pv[j]=0.;
    double discount=1.;
    for(int k=0;k<steps;++k) {
        Step r;if(advance(state,year+k,modes,yes,yes,fees,p,m,r))return 1;
        for(int j=0;j<m.n;++j)pv[j]+=discount*r.C[j];
        discount*=m.discount;state=r.next;
    }
    return 0;
}
inline int paired_present_value(const Step &first,const std::vector<Step> &baseline,int year,
                                const double *future_pol,int country,const Model &m,double &value) {
    CompensatedSum result;result.add(cash_difference(first,baseline[0],country,m));
    Step step=first;double discount=1.;
    int modes[NMAX]={1,1,1};bool yes[NMAX]={true,true,true};double fees[NMAX]={};
    for(int k=1;k<m.horizon;++k) {
        // From an identical full world the declared continuation is identical.
        if(same_world(step.next,baseline[k-1].next,m.n))break;
        Step next;if(advance(step.next,year+k,modes,yes,yes,fees,future_pol,m,next))return 1;
        step=next;discount*=m.discount;
        result.add(discount*cash_difference(step,baseline[k],country,m));
    }
    value=result.value();return 0;
}
inline int project_values(const World &w,int year,int country,double fee,const double *pol,
                          const double *alpha,const double *execute,const Model &m,Valuation &v) {
    int modes[NMAX]={1,1,1};bool a[NMAX]={true,true,true},ex[NMAX]={true,true,true};
    double fees[NMAX]={};fees[country]=fee;
    modes[country]=3;a[country]=ex[country]=false;
    Step pause;if(advance(w,year,modes,a,ex,fees,pol,m,pause))return 1;
    double future_pol[NMAX*8];std::copy(pol,pol+m.n*8,future_pol);
    if(!m.forecast_credit)for(int j=0;j<m.n;++j)future_pol[j*8+4]=future_pol[j*8+5]=0.;
    std::vector<Step> baseline(m.horizon);baseline[0]=pause;
    int future_modes[NMAX]={1,1,1};bool yes[NMAX]={true,true,true};double no_fees[NMAX]={};
    CompensatedSum baseline_pv;baseline_pv.add(pause.C[country]);double discount=1.;
    for(int k=1;k<m.horizon;++k) {
        if(advance(baseline[k-1].next,year+k,future_modes,yes,yes,no_fees,future_pol,m,baseline[k]))return 1;
        discount*=m.discount;baseline_pv.add(discount*baseline[k].C[country]);
    }
    v.baseline=baseline_pv.value();v.pause_cash=0.;
    const double B0=pause.B0[country];
    for(int mode=0;mode<3;++mode) {
        modes[country]=mode;
        // Rejection and accept/fail share world+mode memory. Their current
        // cash and donor transfer are separately evaluated, with no tape.
        a[country]=ex[country]=false;
        Step rejected;if(advance(w,year,modes,a,ex,fees,pol,m,rejected))return 1;
        if(paired_present_value(rejected,baseline,year,future_pol,country,m,v.branch_pv[mode][0]))return 1;
        v.branch_t[mode][0]=rejected.T[country];
        v.branch_productive[mode][0]=rejected.productive[country];
        a[country]=true;ex[country]=false;
        Step failed;if(advance(w,year,modes,a,ex,fees,pol,m,failed))return 1;
        if(!same_world(rejected.next,failed.next,m.n)||cash_difference(rejected,failed,country,m)!=0.)return 2;
        v.branch_pv[mode][1]=v.branch_pv[mode][0];
        v.branch_t[mode][1]=failed.T[country];
        v.branch_productive[mode][1]=failed.productive[country];
        ex[country]=true;
        Step success;if(advance(w,year,modes,a,ex,fees,pol,m,success))return 1;
        if(paired_present_value(success,baseline,year,future_pol,country,m,v.branch_pv[mode][2]))return 1;
        v.branch_t[mode][2]=success.T[country];
        v.branch_productive[mode][2]=success.productive[country];
        v.cash[mode]=event_mixture(v.branch_pv[mode][0],v.branch_pv[mode][1],v.branch_pv[mode][2],alpha[mode],execute[mode])/B0;
        v.transfer[mode]=event_mixture(v.branch_t[mode][0],v.branch_t[mode][1],v.branch_t[mode][2],alpha[mode],execute[mode])/B0;
        v.success[mode]=event_mixture(v.branch_productive[mode][0],v.branch_productive[mode][1],v.branch_productive[mode][2],alpha[mode],execute[mode]);
    }
    return 0;
}
inline int constant_values(const World &w,int year,int country,double fee,const double *pol,
                            const double *alpha,const double *execute,const Model &m,Valuation &v) {
    int modes[NMAX]={1,1,1};bool accepted[NMAX]={true,true,true},executed[NMAX]={true,true,true};
    double fees[NMAX]={};fees[country]=fee;modes[country]=3;accepted[country]=executed[country]=false;
    Step pause;if(advance(w,year,modes,accepted,executed,fees,pol,m,pause))return 1;
    const double B0=pause.B0[country];v.pause_cash=-pause.O[country]/B0;v.baseline=-pause.O[country];
    for(int mode=0;mode<3;++mode) {
        modes[country]=mode;v.cash[mode]=v.transfer[mode]=v.success[mode]=0.;
        for(int b=0;b<3;++b) {
            accepted[country]=b>0;executed[country]=b==2;
            Step r;if(advance(w,year,modes,accepted,executed,fees,pol,m,r))return 1;
            v.branch_pv[mode][b]=(m.roi-1)*r.J[country]-r.O[country];v.branch_t[mode][b]=r.T[country];
            v.branch_productive[mode][b]=r.productive[country];
        }
        v.cash[mode]=event_mixture(v.branch_pv[mode][0],v.branch_pv[mode][1],v.branch_pv[mode][2],alpha[mode],execute[mode])/B0;
        v.transfer[mode]=event_mixture(v.branch_t[mode][0],v.branch_t[mode][1],v.branch_t[mode][2],alpha[mode],execute[mode])/B0;
        v.success[mode]=event_mixture(v.branch_productive[mode][0],v.branch_productive[mode][1],v.branch_productive[mode][2],alpha[mode],execute[mode]);
    }
    return 0;
}
struct Bounds {
    double lo,hi;
    static Bounds atom(double value) {return {value,value};}
    bool zero() const {return lo==0.&&hi==0.;}
};
inline double downward(double x) {return std::nextafter(x,-std::numeric_limits<double>::infinity());}
inline double upward(double x) {return std::nextafter(x,std::numeric_limits<double>::infinity());}
inline Bounds operator+(Bounds a,Bounds b) {
    if(a.zero())return b;if(b.zero())return a;
    return {downward(a.lo+b.lo),upward(a.hi+b.hi)};
}
inline Bounds operator-(Bounds a,Bounds b) {
    if(b.zero())return a;
    if(a.lo==a.hi&&b.lo==b.hi&&a.lo==b.lo)return Bounds::atom(0.);
    return {downward(a.lo-b.hi),upward(a.hi-b.lo)};
}
inline Bounds operator*(Bounds a,Bounds b) {
    if(a.zero()||b.zero())return Bounds::atom(0.);
    if(a.lo==1.&&a.hi==1.)return b;if(b.lo==1.&&b.hi==1.)return a;
    const double values[4]={a.lo*b.lo,a.lo*b.hi,a.hi*b.lo,a.hi*b.hi};
    return {downward(*std::min_element(values,values+4)),upward(*std::max_element(values,values+4))};
}
inline int vote(const Bounds values[4][3],const int8_t *ballots,int rotation,
                const double *cash,const double *transfer,const double *success,double authority) {
    // This filter encloses only the small current utility polynomial. Cash,
    // transfers and productive probabilities are canonical binary64 inputs;
    // it does not claim an interval certificate for the economic forecast.
    auto prefer=[&](int candidate,int incumbent,int player)->int {
        if(incumbent<0)return 1;if(candidate==incumbent)return 0;
        if(cash[candidate]==cash[incumbent]&&transfer[candidate]==transfer[incumbent]
           &&success[candidate]==success[incumbent]
           &&(authority==0.||(candidate==2)==(incumbent==2)))return 0;
        const Bounds a=values[candidate][player],b=values[incumbent][player];
        if(!std::isfinite(a.lo)||!std::isfinite(a.hi)||!std::isfinite(b.lo)||!std::isfinite(b.hi))return -1;
        if(a.lo>b.hi)return 1;if(a.hi<b.lo)return 0;
        return -1; // Overlap is resolved exactly, never declared a tie.
    };
    int order[3]={rotation,(rotation+1)%3,(rotation+2)%3};
    int votes[3]={},first=-1;
    for(int a=0;a<4;++a) {
        votes[order[0]]=a;int middle=-1;
        for(int b=0;b<4;++b) {
            votes[order[1]]=b;int last=-1;
            for(int c=0;c<4;++c) {
                votes[order[2]]=c;int outcome=ballots[(votes[0]*4+votes[1])*4+votes[2]];
                int better=prefer(outcome,last,order[2]);if(better<0)return -1;
                if(better)last=outcome;
            }
            int better=prefer(last,middle,order[1]);if(better<0)return -1;
            if(better)middle=last;
        }
        int better=prefer(middle,first,order[0]);if(better<0)return -1;
        if(better)first=middle;
    }
    return first;
}
inline int choose(int rotation,int old_mode,int g,int z,int s,int project,int cid,
                  const Valuation &v,const Political &p,const Model &m) {
    int ns=p.transitions[s*p.P+project],donor=p.project_pairs[project*2];
    Bounds values[4][3];int next=(rotation+1)%3;
    const double cash[4]={v.cash[0],v.cash[1],v.cash[2],v.pause_cash};
    const double transfer[4]={v.transfer[0],v.transfer[1],v.transfer[2],v.pause_transfer};
    const double success[4]={v.success[0],v.success[1],v.success[2],0.};
    // Multiply every utility by the same positive control grid. Shares and
    // their changes are now exact small integers, not rounded decimal weights.
    for(int mode=0;mode<3;++mode)for(int player=0;player<3;++player) {
        const double units=p.units[s*3+player],change=p.units[ns*3+player]-units;
        const size_t index=(((((size_t)g*3+next)*2+z)*p.S+s)*p.P+project)*3+player;
        const Bounds gain{p.gain_lower[index],p.gain_upper[index]};
        const Bounds probability=Bounds::atom(v.success[mode]);
        Bounds power=probability*(Bounds::atom(p.grid)*gain);
        if(mode==2)power=power+Bounds::atom(p.authorities[cid])*(
            Bounds::atom(p.coordinator[s*3+player]*p.grid-units)-probability*Bounds::atom(change));
        const Bounds money=Bounds::atom(units)*(Bounds::atom(v.cash[mode])-Bounds::atom(v.pause_cash))
            +Bounds::atom((donor==player?p.grid:0)-units)*(Bounds::atom(v.transfer[mode])-Bounds::atom(v.pause_transfer));
        values[mode][player]=money+Bounds::atom(m.influence)*power;
    }
    for(int player=0;player<3;++player)values[3][player]=Bounds::atom(0.);
    const int result=vote(values,p.ballots+((size_t)s*9+cid)*64,rotation,cash,transfer,success,p.authorities[cid]);
    if(result>=0)return result;
    return p.refine?p.refine(g,rotation,z,s,old_mode,project,cash,transfer,success):-1;
}
inline int run_project_path(const double *pol,int paths,int years,int path,const double *discount_weights,
                           const int32_t *initial,const double *tape,const double *project_tape,
                           const Model &m,const Political &p,double *out,int32_t *audit) {
    World world{};int z[NMAX],state[NMAX],lastcid[NMAX],rule[NMAX];double streak[NMAX]={};
    double sums[NMAX][PMETRICS]={};
    for(int j=0;j<m.n;++j) {
        const double *c=m.country+j*FIELDS;
        world.x[j][K]=c[K0];world.x[j][H]=c[HINIT];world.x[j][E]=c[EINIT];world.x[j][F]=1.;world.previous[j]=0;
        z[j]=initial[path*m.n+j];state[j]=p.initial;lastcid[j]=-1;rule[j]=(int)pol[j*8+7];
    }
    for(int t=0;t<years;++t) {
        int modes[NMAX],project[NMAX],cid[NMAX];double fees[NMAX],alphas[NMAX][3],exec[NMAX][3];
        bool accepted[NMAX],executed[NMAX],largest[NMAX],positive[NMAX];Valuation values[NMAX];
        size_t off=((size_t)t*3*paths+path)*m.n;
        for(int j=0;j<m.n;++j) {
            double draw=project_tape[((size_t)t*paths+path)*m.n+j];int k=0;
            while(k<p.P-1&&draw>p.cdf[state[j]*p.P+k])++k;
            project[j]=k;int s=state[j],g=rule[j];
            cid[j]=p.selectors[((size_t)g*2+z[j])*p.S*p.P+s*p.P+k];
            bool changed=lastcid[j]>=0&&cid[j]!=lastcid[j];
            fees[j]=m.rule_cost*changed;sums[j][12]+=changed;
            for(int mode=0;mode<3;++mode) {
                alphas[j][mode]=m.c[ALPHA0+z[j]*3+mode];
                if(mode==2&&m.c[INERTIA]!=0)alphas[j][mode]*=1-m.c[INERTIA]*(-std::expm1(-streak[j]/8));
                exec[j][mode]=m.c[EXEC0+z[j]*3+mode];
            }
            if(m.valuation) {
                int status=project_values(world,t,j,fees[j],pol,alphas[j],exec[j],m,values[j]);if(status)return status;
            } else {int status=constant_values(world,t,j,fees[j],pol,alphas[j],exec[j],m,values[j]);if(status)return status;}
            modes[j]=choose(t%3,world.previous[j],g,z[j],s,k,cid[j],values[j],p,m);
            if(modes[j]<0||modes[j]>3)return 3;
            if(audit) {
                int32_t *record=audit+(((size_t)path*years+t)*m.n+j)*4;
                record[0]=modes[j];record[1]=s;record[2]=k;record[3]=cid[j];
            }
            int mode=modes[j]==3?world.previous[j]:modes[j];
            accepted[j]=modes[j]!=3&&tape[off+j]<alphas[j][mode];
            executed[j]=accepted[j]&&tape[off+(size_t)paths*m.n+j]<exec[j][mode];
            double best=*std::max_element(values[j].cash,values[j].cash+3)-values[j].pause_cash;
            positive[j]=best>0.;
            largest[j]=p.weights[s*3+p.project_pairs[k*2]]>=*std::max_element(p.weights+s*3,p.weights+s*3+3);
            sums[j][15]+=positive[j];sums[j][16]+=positive[j]&&modes[j]==3;
            sums[j][17]+=largest[j];sums[j][19]+=near_threshold(world,j,m);
            sums[j][20]+=best;sums[j][21]+=modes[j]==3?0.:values[j].cash[mode]-values[j].pause_cash;
            sums[j][22]+=modes[j]==3?0.:values[j].transfer[mode];
            sums[j][26]+=modes[j]==3?0.:values[j].success[mode];
        }
        Step step;if(advance(world,t,modes,accepted,executed,fees,pol,m,step))return 1;
        for(int j=0;j<m.n;++j) {
            int next=step.productive[j]?p.transitions[state[j]*p.P+project[j]]:state[j];
            sums[j][11]+=next!=state[j];state[j]=next;
            double Ynext=output(step.next,j,t+1,m),y0=m.country[j*FIELDS+GDP];
            sums[j][0]+=discount_weights[t]*std::log(Ynext/y0);
            sums[j][1]+=discount_weights[t]*step.C[j]/y0;
            sums[j][3]+=step.J[j];sums[j][4]+=step.B[j];sums[j][5]+=step.Y[j];
            sums[j][6]+=accepted[j];sums[j][7]+=executed[j];sums[j][8]+=modes[j]==3;
            sums[j][13]+=step.fee[j];sums[j][14]+=modes[j]==2;
            sums[j][18]+=largest[j]&&step.productive[j];
            streak[j]=step.next.previous[j]==2?streak[j]+1:std::max(0.,streak[j]-1);
            lastcid[j]=cid[j];
            if(!(tape[off+2*(size_t)paths*m.n+j]<m.c[PERSIST]))z[j]=1-z[j];
        }
        world=step.next;
    }
    for(int j=0;j<m.n;++j) {
        sums[j][2]=output(world,j,years,m);sums[j][9]=std::log1p(world.x[j][D]/m.c[RESEARCH_SCALE]);
        sums[j][10]=std::min(world.x[j][H],world.x[j][E]);
        for(int k=6;k<=8;++k)sums[j][k]/=years;
        for(int k=14;k<=22;++k)sums[j][k]/=years;
        for(int k=0;k<3;++k)sums[j][23+k]=sums[j][9]>=k+1.;
        sums[j][26]/=years;
        std::copy(sums[j],sums[j]+PMETRICS,out+j*PMETRICS);
    }
    return 0;
}
}
extern "C" int evaluate_project_country(const double *policies,int64_t profiles,int n,int paths,int years,int workers,
 const double *c,const double *country,const double *supply,const double *growth,const double *gridcap,
 const double *discount_weights,const double *targets,const int32_t *initial,const double *tape,const double *project_tape,
 int groups,int states,int nprojects,int initial_control,const int8_t *selectors,const int8_t *ballots,
 const int32_t *transitions,const int32_t *project_pairs,const double *cdf,const double *weights,
 const double *coordinator,const double *authorities,const double *power,const double *settings,
 int grid,const int32_t *control_units,const double *gain_lower,const double *gain_upper,VoteRefiner refiner,
 int horizon,int forecast_credit,int valuation,int analytic,int pathwise,double *output_array,int32_t *audit) {
    Model m{n,horizon,forecast_credit,analytic,valuation,c,country,supply,growth,gridcap,targets,
            settings[0],settings[1],settings[2],settings[3]};
    Political p{groups,states,nprojects,initial_control,selectors,ballots,transitions,project_pairs,cdf,weights,coordinator,authorities,power,
        grid,control_units,gain_lower,gain_upper,refiner};
    int status=0;
    #pragma omp parallel for num_threads(workers) schedule(static) reduction(max:status)
    for(int64_t profile=0;profile<profiles;++profile) {
        double sum[NMAX*PMETRICS]={};
        for(int path=0;path<paths;++path) {
            double result[NMAX*PMETRICS];
            int failed=run_project_path(policies+profile*n*8,paths,years,path,discount_weights,initial,tape,project_tape,m,p,result,
                audit?audit+(size_t)profile*paths*years*n*4:nullptr);
            status=std::max(status,failed);if(failed)continue;
            if(pathwise)std::copy(result,result+n*PMETRICS,output_array+(profile*paths+path)*n*PMETRICS);
            else for(int j=0;j<n*PMETRICS;++j)sum[j]+=result[j];
        }
        if(!pathwise)for(int j=0;j<n*PMETRICS;++j)output_array[profile*n*PMETRICS+j]=sum[j]/paths;
    }
    return status;
}
extern "C" int project_vote(int grid,int states,int projects,int g,int rotation,int climate,int state,int old_mode,
 int project,int cid,const int32_t *control_units,const int32_t *transitions,const int32_t *project_pairs,
 const int8_t *ballots,const double *coordinator,const double *authorities,const double *gain_lower,const double *gain_upper,
 const double *cash,const double *transfer,const double *success,double influence,VoteRefiner refiner) {
    Political p{};p.grid=grid;p.S=states;p.P=projects;p.units=control_units;p.transitions=transitions;
    p.project_pairs=project_pairs;p.ballots=ballots;p.coordinator=coordinator;p.authorities=authorities;
    p.gain_lower=gain_lower;p.gain_upper=gain_upper;p.refine=refiner;
    Model m{};m.influence=influence;
    Valuation v{};std::copy(cash,cash+3,v.cash);v.pause_cash=cash[3];
    std::copy(transfer,transfer+3,v.transfer);v.pause_transfer=transfer[3];std::copy(success,success+3,v.success);
    return choose(rotation,old_mode,g,climate,state,project,cid,v,p,m);
}
extern "C" int project_valuation(const double *state,const int32_t *previous,int n,int year,int target,
 const double *policies,const double *alpha,const double *execution,double fee,
 const double *c,const double *country,const double *supply,const double *growth,const double *gridcap,
 const double *targets,double discount,int horizon,int forecast_credit,int analytic,double *result) {
    World w{};for(int j=0;j<n;++j){std::copy(state+j*7,state+j*7+7,w.x[j]);w.previous[j]=previous[j];}
    Model m{n,horizon,forecast_credit,analytic,1,c,country,supply,growth,gridcap,targets,discount,1.,1.6,fee};
    Valuation v;int status=project_values(w,year,target,fee,policies,alpha,execution,m,v);if(status)return status;
    for(int mode=0;mode<3;++mode) {
        double *r=result+mode*13;r[0]=v.cash[mode];r[1]=v.transfer[mode];r[2]=v.success[mode];
        for(int b=0;b<3;++b){r[3+b]=v.branch_pv[mode][b];r[6+b]=v.branch_t[mode][b];r[10+b]=v.branch_productive[mode][b];}
        r[9]=v.baseline;
    }
    return 0;
}
extern "C" int project_openmp() {
#ifdef _OPENMP
    return 1;
#else
    return 0;
#endif
}
