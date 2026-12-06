import numpy as np
class Chart:
 def __init__(self,base,pairs,lengths):
  self.base=base.copy();self.pairs=pairs;self.lengths=lengths;self.n=[];self.e=[]
  for (i,j),d in zip(pairs,lengths):
   n=base[j]-base[i];n/=np.linalg.norm(n);axis=np.eye(3)[np.argmin(abs(n))];e1=np.cross(n,axis);e1/=np.linalg.norm(e1);e2=np.cross(n,e1);self.n.append(n);self.e.append(np.array([e1,e2]).T)
  self.n=np.array(self.n);self.e=np.array(self.e);_,A,_=self.raw(np.zeros(124));self.L=np.linalg.cholesky(A.T@A/48);self.W=np.linalg.inv(self.L.T)
 def raw(self,q):
  x=self.base.copy();x[:28]+=q[:84].reshape(28,3);A=np.zeros((144,124));A[:84,:84]=np.eye(84);dots=[]
  for k,((i,j),d) in enumerate(zip(self.pairs,self.lengths)):
   w=self.n[k]+self.e[k]@q[84+2*k:86+2*k]/d;norm=np.linalg.norm(w);n=w/norm;x[j]=x[i]+d*n;A[3*j:3*j+3,3*i:3*i+3]=np.eye(3);A[3*j:3*j+3,84+2*k:86+2*k]=(np.eye(3)-np.outer(n,n))@self.e[k]/norm;dots.append(float(n@self.n[k]))
  return x,A,dots
 def decode(self,z):
  x,A,dots=self.raw(self.W@z);return x,A@self.W,dots
