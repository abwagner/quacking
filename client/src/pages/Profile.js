import React from 'react';
import { Typography } from '@mui/material';

const Profile = () => {
  return (
    <div>
      <Typography variant="h4" component="h1" gutterBottom>
        Profile
      </Typography>
      <Typography variant="body1">
        Your profile information and settings will be displayed here.
      </Typography>
    </div>
  );
};

export default Profile;
