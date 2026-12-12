// v9 project valuation and realized economy.
// Pure macro steps are shared by counterfactual and realized transitions.
// The technical forecast never receives a random tape. Historical kernels stay frozen.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <array>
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
        double refund=r.B[j]-r.O[j]-r.T[j]-r.J[j];
        r.C[j]=r.Y[j]-ordinary[j]-r.B0[j]-nd[j]+sd[j]+r.T[j]+refund;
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
inline int project_values(const World &w,int year,int country,double fee,const double *pol,
                          const double *alpha,const double *execute,const Model &m,Valuation &v) {
    int modes[NMAX]={1,1,1};bool a[NMAX]={true,true,true},ex[NMAX]={true,true,true};
    double fees[NMAX]={};fees[country]=fee;
    modes[country]=3;a[country]=ex[country]=false;
    Step pause;if(advance(w,year,modes,a,ex,fees,pol,m,pause))return 1;
    double pv[NMAX];if(continuation(pause.next,year+1,m.horizon-1,pol,m,pv))return 1;
    v.baseline=pause.C[country]+m.discount*pv[country];v.pause_cash=0.;
    const double B0=pause.B0[country];
    for(int mode=0;mode<3;++mode) {
        modes[country]=mode;
        // Rejection and accept/fail share world+mode memory. Their current
        // cash and donor transfer are separately evaluated, with no tape.
        a[country]=ex[country]=false;
        Step rejected;if(advance(w,year,modes,a,ex,fees,pol,m,rejected))return 1;
        if(continuation(rejected.next,year+1,m.horizon-1,pol,m,pv))return 1;
        const double failure_continuation=m.discount*pv[country];
        v.branch_pv[mode][0]=rejected.C[country]+failure_continuation-v.baseline;
        v.branch_t[mode][0]=rejected.T[country];
        v.branch_productive[mode][0]=rejected.productive[country];
        a[country]=true;ex[country]=false;
        Step failed;if(advance(w,year,modes,a,ex,fees,pol,m,failed))return 1;
        for(int j=0;j<m.n;++j)for(int k=0;k<7;++k)
            if(rejected.next.x[j][k]!=failed.next.x[j][k])return 2;
        v.branch_pv[mode][1]=failed.C[country]+failure_continuation-v.baseline;
        v.branch_t[mode][1]=failed.T[country];
        v.branch_productive[mode][1]=failed.productive[country];
        ex[country]=true;
        Step success;if(advance(w,year,modes,a,ex,fees,pol,m,success))return 1;
        if(continuation(success.next,year+1,m.horizon-1,pol,m,pv))return 1;
        v.branch_pv[mode][2]=success.C[country]+m.discount*pv[country]-v.baseline;
        v.branch_t[mode][2]=success.T[country];
        v.branch_productive[mode][2]=success.productive[country];
        double probabilities[3]={1-alpha[mode],alpha[mode]*(1-execute[mode]),alpha[mode]*execute[mode]};
        v.cash[mode]=v.transfer[mode]=0.;
        for(int b=0;b<3;++b) {v.cash[mode]+=probabilities[b]*v.branch_pv[mode][b]/B0;v.transfer[mode]+=probabilities[b]*v.branch_t[mode][b]/B0;}
        v.success[mode]=probabilities[2]*success.productive[country];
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
        const double probability[3]={1-alpha[mode],alpha[mode]*(1-execute[mode]),alpha[mode]*execute[mode]};
        for(int b=0;b<3;++b) {
            accepted[country]=b>0;executed[country]=b==2;
            Step r;if(advance(w,year,modes,accepted,executed,fees,pol,m,r))return 1;
            v.branch_pv[mode][b]=(m.roi-1)*r.J[country]-r.O[country];v.branch_t[mode][b]=r.T[country];
            v.branch_productive[mode][b]=r.productive[country];
            v.cash[mode]+=probability[b]*v.branch_pv[mode][b]/B0;
            v.transfer[mode]+=probability[b]*v.branch_t[mode][b]/B0;
            v.success[mode]+=probability[b]*r.productive[country];
        }
    }
    return 0;
}
inline double expected_power(const Political &p,int g,int rotation,int z,int s,int mode,int player,double persistence) {
    size_t i=(((((size_t)g*3+rotation)*2+z)*p.S+s)*3+mode)*3+player;
    size_t j=(((((size_t)g*3+rotation)*2+1-z)*p.S+s)*3+mode)*3+player;
    return persistence*p.power[i]+(1-persistence)*p.power[j];
}
inline int vote(const double values[4][3],const int8_t *ballots,int rotation) {
    int order[3]={rotation,(rotation+1)%3,(rotation+2)%3};
    int votes[3]={},first=3;double firstvalue=-std::numeric_limits<double>::infinity();
    for(int a=0;a<4;++a) {
        votes[order[0]]=a;int middle=3;double middlevalue=-std::numeric_limits<double>::infinity();
        for(int b=0;b<4;++b) {
            votes[order[1]]=b;int last=3;double lastvalue=-std::numeric_limits<double>::infinity();
            for(int c=0;c<4;++c) {
                votes[order[2]]=c;int outcome=ballots[(votes[0]*4+votes[1])*4+votes[2]];
                double x=values[outcome][order[2]];
                if(x>lastvalue){lastvalue=x;last=outcome;}
            }
            double x=values[last][order[1]];
            if(x>middlevalue){middlevalue=x;middle=last;}
        }
        double x=values[middle][order[0]];
        if(x>firstvalue){firstvalue=x;first=middle;}
    }
    return first;
}
inline int choose(const World &w,int t,int country,int g,int z,int s,int project,int cid,
                  const Valuation &v,const Political &p,const Model &m) {
    int ns=p.transitions[s*p.P+project],donor=p.project_pairs[project*2];
    double values[4][3];int next=(t+1)%3;
    for(int mode=0;mode<3;++mode)for(int player=0;player<3;++player) {
        double share=p.weights[s*3+player],expected=share+v.success[mode]*(p.weights[ns*3+player]-share);
        if(mode==2)expected=(1-p.authorities[cid])*expected+p.authorities[cid]*p.coordinator[s*3+player];
        double continuation=(1-v.success[mode])*expected_power(p,g,next,z,s,mode,player,m.c[PERSIST])+
                             v.success[mode]*expected_power(p,g,next,z,ns,mode,player,m.c[PERSIST]);
        values[mode][player]=share*v.cash[mode]+((donor==player)-share)*v.transfer[mode]+
                            m.influence*(expected+m.discount*continuation);
    }
    for(int player=0;player<3;++player) {
        double share=p.weights[s*3+player];
        values[3][player]=share*v.pause_cash+m.influence*(share+m.discount*
            expected_power(p,g,next,z,s,w.previous[country],player,m.c[PERSIST]));
    }
    return vote(values,p.ballots+((size_t)s*9+cid)*64,t%3);
}
inline int run_project_path(const double *pol,int paths,int years,int path,const double *discount_weights,
                           const int32_t *initial,const double *tape,const double *project_tape,
                           const Model &m,const Political &p,double *out) {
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
            modes[j]=choose(world,t,j,g,z[j],s,k,cid[j],values[j],p,m);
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
 int horizon,int forecast_credit,int valuation,int analytic,int pathwise,double *output_array) {
    Model m{n,horizon,forecast_credit,analytic,valuation,c,country,supply,growth,gridcap,targets,
            settings[0],settings[1],settings[2],settings[3]};
    Political p{groups,states,nprojects,initial_control,selectors,ballots,transitions,project_pairs,cdf,weights,coordinator,authorities,power};
    int status=0;
    #pragma omp parallel for num_threads(workers) schedule(static) reduction(max:status)
    for(int64_t profile=0;profile<profiles;++profile) {
        double sum[NMAX*PMETRICS]={};
        for(int path=0;path<paths;++path) {
            double result[NMAX*PMETRICS];
            int failed=run_project_path(policies+profile*n*8,paths,years,path,discount_weights,initial,tape,project_tape,m,p,result);
            status=std::max(status,failed);if(failed)continue;
            if(pathwise)std::copy(result,result+n*PMETRICS,output_array+(profile*paths+path)*n*PMETRICS);
            else for(int j=0;j<n*PMETRICS;++j)sum[j]+=result[j];
        }
        if(!pathwise)for(int j=0;j<n*PMETRICS;++j)output_array[profile*n*PMETRICS+j]=sum[j]/paths;
    }
    return status;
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
